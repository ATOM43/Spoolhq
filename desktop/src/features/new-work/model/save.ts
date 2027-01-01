import { useRef, useState } from "react";

import {
  createFeature,
  listFeatures,
  loadFeature,
  saveFeature,
  useRefreshFeature,
  type FeatureDetail,
  type SavedBrief,
} from "@/entities/feature";
import {
  addUiReference,
  base64,
  useGeneratePlan,
  useUiReferences,
} from "@/entities/plan";
import { DaemonError } from "@/shared/api";

import { bodyOf, inputOf, sameBrief, type BriefInput } from "./brief";
import { freeName, type Shot } from "./shots";

export interface SaveFailure {
  message: string;
  /** The brief changed on disk: what it says now, and its ETag. */
  conflict: SavedBrief | null;
  /** Whether it was to be planned too. */
  plan: boolean;
  /** It may be saved all the same: the answer got lost. */
  unsure: boolean;
}

const messageOf = (error: unknown) =>
  error instanceof Error ? error.message : String(error);

const refusal = (error: unknown) =>
  error instanceof DaemonError && error.detail.kind === "api"
    ? error.detail
    : null;

/** What one dialog has done so far, so that a retry goes on from there. */
interface Done {
  brief: SavedBrief | null;
  /** What the brief was last made from. The daemon may have changed it: a heading in a report
   * gets deeper. */
  from: BriefInput | null;
  /** The briefs before a brief was sent whose answer never came, and what it said. */
  asked: { before: string[]; input: BriefInput } | null;
  /** The name each screenshot is sent under, kept for a retry. */
  names: Map<number, string>;
  /** Sent, but no answer came. */
  unsure: Set<number>;
}

/**
 * Save the brief, then its screenshots one after the other, since each is a commit, then
 * start the planner. It stops at the first step that fails; the next call goes on from there
 * and never makes a second brief or a second image, even when an answer got lost.
 */
export function useSaveWork(project: string, opened: SavedBrief | null) {
  const done = useRef<Done>({
    brief: opened,
    from: opened && inputOf(opened.feature),
    asked: null,
    names: new Map(),
    unsure: new Set(),
  });
  const [id, setId] = useState(opened?.feature.id ?? null);
  const [saved, setSaved] = useState(opened && inputOf(opened.feature));
  const [sent, setSent] = useState<readonly number[]>([]);
  const [step, setStep] = useState<string | null>(null);
  const [failure, setFailure] = useState<SaveFailure | null>(null);
  const references = useUiReferences(project);
  const generate = useGeneratePlan(project);
  const refresh = useRefreshFeature(project);

  /** The brief of a request whose answer got lost, if the daemon made it. */
  const findLost = async (): Promise<SavedBrief | null> => {
    const { asked } = done.current;
    if (asked === null) {
      return null;
    }
    const { features } = await listFeatures(project);
    const made = features.find(
      (feature) =>
        !asked.before.includes(feature.id) &&
        feature.kind === asked.input.kind &&
        feature.title === asked.input.title.trim(),
    );
    if (made === undefined) {
      return null;
    }
    const found = await loadFeature(project, made.id);
    done.current.from = inputOf(found.feature);
    return found;
  };
  const create = async (input: BriefInput): Promise<SavedBrief> => {
    const found = await findLost();
    if (found !== null) {
      return found;
    }
    const before = (await listFeatures(project)).features.map((f) => f.id);
    done.current.asked = { before, input };
    try {
      const made = await createFeature(project, bodyOf(input));
      done.current.from = input;
      return made;
    } catch (error) {
      if (refusal(error)) {
        done.current.asked = null;
      }
      throw error;
    }
  };
  const saveBrief = async (input: BriefInput): Promise<string> => {
    const now = done.current;
    now.brief ??= await create(input);
    now.asked = null;
    const { feature, etag } = now.brief;
    setId(feature.id);
    if (now.from === null || !sameBrief(now.from, input)) {
      now.brief = await saveFeature(project, feature.id, bodyOf(input), etag);
      now.from = input;
    }
    setSaved(input);
    return feature.id;
  };
  const sendShot = async (feature: string, shot: Shot) => {
    const { names, unsure } = done.current;
    const taken = references.data?.images.map((image) => image.name) ?? [];
    const name =
      names.get(shot.id) ?? freeName(`${feature}-${shot.name}`, taken);
    names.set(shot.id, name);
    try {
      await addUiReference(project, name, {
        content: await base64(shot.file),
        replace: false,
        view: shot.view,
      });
    } catch (error) {
      const refused = refusal(error);
      if (refused === null) {
        unsure.add(shot.id);
      } else if (refused.code !== "already_exists") {
        unsure.delete(shot.id);
      } else if (unsure.has(shot.id)) {
        return; // it arrived the last time
      } else {
        names.delete(shot.id); // somebody else's image: the next try takes another name
      }
      throw error;
    }
  };

  const run = async (
    input: BriefInput,
    shots: readonly Shot[],
    plan: boolean,
  ): Promise<boolean> => {
    setFailure(null);
    let what = "Couldn't save the brief";
    try {
      setStep("Saving the brief…");
      const feature = await saveBrief(input);
      const left = shots.filter((shot) => !sent.includes(shot.id));
      for (const shot of left) {
        what = `${feature} is saved, but the screenshot ${shot.name} wasn't added`;
        setStep(`Adding the screenshot ${shot.name}…`);
        await sendShot(feature, shot);
        setSent((all) => [...all, shot.id]);
      }
      if (plan) {
        what = `${feature} is saved, but the planner didn't start`;
        setStep("Starting the planner…");
        await generate.mutateAsync(feature);
      }
      return true;
    } catch (error) {
      const refused = refusal(error);
      const changed = refused?.code === "edit_conflict" && refused.etag;
      setFailure({
        message: `${what}: ${messageOf(error)}`,
        conflict: changed
          ? { feature: refused.current as FeatureDetail, etag: changed }
          : null,
        plan,
        unsure: done.current.asked !== null,
      });
      return false;
    } finally {
      setStep(null);
      const made = done.current.brief?.feature.id;
      if (made !== undefined) {
        void refresh(made);
      }
    }
  };

  return {
    /** The saved brief's id; null before there is one. */
    id,
    /** What the saved brief was made from; null before there is one. */
    saved,
    sent,
    /** What goes on now. */
    step,
    failure,
    run,
    /** Go on from the brief as it is on disk now: its text, for the form. */
    takeOver: (brief: SavedBrief): BriefInput => {
      const input = inputOf(brief.feature);
      done.current.brief = brief;
      done.current.from = input;
      setSaved(input);
      setFailure(null);
      return input;
    },
  };
}
