import { useCallback, useState } from "react";

import { kindOf, type BriefKind } from "@/entities/feature";
import { isPlanning, usePlan, waitingDrafts } from "@/entities/plan";
import {
  CONFIRM_FIRST,
  FINISH_MOVE_FIRST,
  type ProjectDetail,
} from "@/entities/project";
import type { WorkBlocker } from "@/features/new-work";
import {
  openProjectSettings,
  openSettings,
  SET_UP_FIRST,
  usePlannerBlocker,
} from "@/features/settings";
import type { SpecBlockers } from "@/widgets/spec-editor";

import { fixFirst } from "./state";

const PLANNING = "Planner is running";
/** The daemon's words for the same states (`services/planner/features.py`). */
const DESCRIBE_FIRST =
  "Describe the project first: one sentence in CONTEXT.md is enough";
const CONFIRM_TEXT_FIRST = "Confirm CONTEXT.md first";

/** What stands on the page above the tabs, where the user can change it. */
const ON_PAGE: readonly string[] = [FINISH_MOVE_FIRST, CONFIRM_FIRST];

/** The bars above the tabs. */
export const BARS_ID = "project-bars";

const SPEC_LOADING: SpecBlockers = {
  everything: "CONTEXT.md isn't loaded yet",
  feature: null,
};

/** The New work dialog of the page, and why work can't be planned now as far as the app
 * knows; the daemon checks all of it again. */
export function useNewWork(
  project: ProjectDetail,
  show: (tab: "spec" | "tickets") => void,
) {
  const [open, setOpen] = useState<{
    feature: string | null;
    kind?: BriefKind;
  } | null>(null);
  const [spec, setSpec] = useState(SPEC_LOADING);
  const plan = usePlan(project.name).data;
  const planner = usePlannerBlocker(project.name);
  const planning = isPlanning(plan);

  const blockerFor = (
    feature: string | null,
    kind: BriefKind = feature === null ? "feature" : kindOf(feature),
  ): WorkBlocker | null => {
    const openSpec = {
      link: "Open Spec",
      go: () => {
        show("spec");
      },
    };
    const openTickets = {
      link: "Show the tickets",
      inTickets: true,
      go: () => {
        show("tickets");
      },
    };
    const top = {
      link: "Show it",
      go: () => {
        // After the closed dialog gave the focus back to its button.
        setTimeout(() => document.getElementById(BARS_ID)?.focus());
      },
    };
    if (project.settings_error) {
      return { reason: fixFirst(project), ...top };
    }
    if (planner !== null) {
      return ON_PAGE.includes(planner)
        ? { reason: planner, ...top }
        : planner === SET_UP_FIRST
          ? {
              reason: planner,
              link: "Open Settings",
              go: () => {
                openSettings("agents");
              },
            }
          : {
              reason: planner,
              link: "Open agent settings",
              go: openProjectSettings,
            };
    }
    if (planning) {
      return { reason: PLANNING, ...openTickets };
    }
    // A bug is planned from its report and the code.
    if (kind === "feature") {
      if (project.context?.state === "missing") {
        return { reason: DESCRIBE_FIRST, ...openSpec };
      }
      if (project.context?.state === "unconfirmed") {
        return { reason: CONFIRM_TEXT_FIRST, ...openSpec };
      }
      if (spec.feature !== null) {
        return { reason: spec.feature, ...openSpec, appOnly: true };
      }
    }
    if (project.setup_refusal) {
      return {
        reason: project.setup_refusal,
        link: "Open the project's settings",
        go: openProjectSettings,
      };
    }
    const waiting = waitingDrafts(plan, feature);
    return waiting === null ? null : { reason: waiting, ...openTickets };
  };

  // Nothing approved, and CONTEXT.md says what to build, not what is there.
  const unplanned =
    project.total === project.draft && !project.context?.described;
  return {
    open,
    blockerFor,
    /** The Spec tab reports here. */
    onSpecBlockers: setSpec,
    everything: unplanned
      ? { blocker: planning ? PLANNING : spec.everything }
      : null,
    onNewWork: useCallback(() => {
      setOpen({ feature: null });
    }, []),
    /** The same once more, for a brief that is approved. */
    onNewOf: useCallback((kind: BriefKind) => {
      setOpen({ feature: null, kind });
    }, []),
    onOpenBrief: useCallback((feature: string) => {
      setOpen({ feature });
    }, []),
    onClose: useCallback(() => {
      setOpen(null);
    }, []),
  };
}
