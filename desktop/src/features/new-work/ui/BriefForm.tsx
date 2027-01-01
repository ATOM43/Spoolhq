import { CircleX, LoaderCircle, TriangleAlert } from "lucide-react";
import { useEffect, useId, useState } from "react";

import { useFeature, type SavedBrief } from "@/entities/feature";
import {
  Button,
  describedBy,
  Field,
  Input,
  ReasonButton,
  Textarea,
} from "@/shared/ui";

import { useShotsBlocker, type WorkBlocker } from "../model/blocker";
import {
  briefBlocker,
  briefErrors,
  counter,
  TEXT_MAX,
  TITLE_MAX,
  type BriefInput,
} from "../model/brief";
import { KINDS } from "../model/kinds";
import { useSaveWork } from "../model/save";
import { readShots, type Shot } from "../model/shots";
import { BlockerLink } from "./BlockerLink";
import { Screenshots } from "./Screenshots";

const EMPTY: BriefInput = { title: "", text: "" };
const HELP = "What it should do, for whom, and what must not change. Markdown.";

/** A new brief, or a saved one that isn't approved yet. */
export function BriefForm({
  project,
  opened,
  blockerFor,
  onGuard,
  onCancel,
  onLeave,
  onSaved,
}: {
  project: string;
  /** Null: a new one. */
  opened: SavedBrief | null;
  /** Why this feature can't be planned now, as far as the app knows. */
  blockerFor: (id: string | null) => WorkBlocker | null;
  /** Whether leaving would lose something, and whether it is being saved. */
  onGuard: (guard: { dirty: boolean; busy: boolean }) => void;
  onCancel: () => void;
  /** Leave for another place, asking first like Cancel. */
  onLeave: (go: () => void) => void;
  onSaved: (planned: boolean) => void;
}) {
  const id = useId();
  const [shots, setShots] = useState<Shot[]>([]);
  const [refused, setRefused] = useState<string[]>([]);
  const work = useSaveWork(project, opened);
  const saved = work.saved ?? EMPTY;
  const [input, setInput] = useState(saved);
  const shotsBlocker = useShotsBlocker(project);
  const now = useFeature(project, work.id).data?.feature;

  const typed = input.title !== saved.title || input.text !== saved.text;
  const unsent = shots.some((shot) => !work.sent.includes(shot.id));
  const dirty = typed || unsent;
  const busy = work.step !== null;
  useEffect(() => {
    onGuard({ dirty, busy });
  }, [dirty, busy, onGuard]);

  const errors = briefErrors(input);
  // The daemon's word counts once it knows the feature; before, what the app knows.
  const local = blockerFor(work.id);
  const planned = (now?.tickets.length ?? 0) > 0;
  const planReason = now
    ? (now.plan_blocked ?? (local?.appOnly ? local.reason : null))
    : (local?.reason ?? null);
  const first =
    work.step ??
    (work.failure?.conflict ? "Reload or keep yours first" : null) ??
    briefBlocker(input);
  const save = async (plan: boolean) => {
    if (await work.run(input, shots, plan)) {
      onSaved(plan);
    }
  };
  const add = (files: readonly File[]) => {
    if (files.length === 0 || busy) {
      return;
    }
    if (shotsBlocker !== null) {
      setRefused([shotsBlocker]);
      return;
    }
    void readShots(files, shots).then((read) => {
      setShots((all) => [...all, ...read.shots]);
      setRefused(read.refused);
    });
  };
  const conflict = work.failure?.conflict ?? null;
  const conflictPlan = work.failure?.plan ?? false;

  return (
    <form
      aria-label={opened ? `Brief of ${opened.feature.id}` : "New feature"}
      className="flex flex-col gap-5"
      onSubmit={(event) => {
        event.preventDefault();
      }}
      onPaste={(event) => {
        const files = [...event.clipboardData.files];
        if (files.length > 0) {
          event.preventDefault();
          add(files);
        }
      }}
      onDragOver={(event) => {
        event.preventDefault();
      }}
      onDrop={(event) => {
        const files = [...event.dataTransfer.files];
        if (files.length > 0) {
          event.preventDefault();
          add(files);
        }
      }}
    >
      {KINDS.map((kind) => (
        <p key={kind.id} className="text-sm">
          <span className="font-semibold">{kind.name}</span>{" "}
          <span className="text-ink-muted">{kind.about}</span>
        </p>
      ))}
      <Field id={`${id}-title`} label="Title" error={errors.title}>
        <Input
          id={`${id}-title`}
          autoFocus
          value={input.title}
          disabled={busy}
          aria-invalid={errors.title !== null}
          aria-describedby={describedBy(`${id}-title`)}
          onChange={(event) => {
            setInput({ ...input, title: event.target.value });
          }}
        />
        <Count text={input.title} max={TITLE_MAX} />
      </Field>
      <Field
        id={`${id}-text`}
        label="What it should do"
        hint={HELP}
        error={errors.text}
      >
        <Textarea
          id={`${id}-text`}
          rows={8}
          className="max-h-[40vh]"
          value={input.text}
          disabled={busy}
          aria-invalid={errors.text !== null}
          aria-describedby={describedBy(`${id}-text`)}
          onChange={(event) => {
            setInput({ ...input, text: event.target.value });
          }}
        />
        <Count text={input.text} max={TEXT_MAX} />
      </Field>
      <Screenshots
        project={project}
        shots={shots}
        sent={work.sent}
        refused={refused}
        busy={work.step}
        onAdd={add}
        onChange={setShots}
      />
      <div className="sticky bottom-0 flex flex-col gap-2 border-t bg-surface py-3">
        {work.failure && !conflict ? (
          <p
            role="alert"
            className="flex max-h-28 items-start gap-2 overflow-auto rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-sm"
          >
            <CircleX
              aria-hidden
              className="mt-0.5 size-4 shrink-0 text-danger"
            />
            <span className="min-w-0 break-words whitespace-pre-line">
              {work.failure.message}
            </span>
          </p>
        ) : null}
        {conflict ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-2 rounded-md border border-warning bg-surface-sunken px-3 py-2 text-sm"
          >
            <TriangleAlert aria-hidden className="size-4 text-warning" />
            <span>{conflict.feature.id} changed on disk</span>·
            <Button
              type="button"
              variant="link"
              size="sm"
              className="px-0"
              onClick={() => {
                setInput(work.takeOver(conflict));
              }}
            >
              Reload
            </Button>
            ·
            <Button
              type="button"
              variant="link"
              size="sm"
              className="px-0"
              onClick={() => {
                work.takeOver(conflict);
                void save(conflictPlan);
              }}
            >
              Keep mine
            </Button>
          </div>
        ) : null}
        {planned ? (
          <p className="text-sm text-ink-muted">
            It has draft tickets. After a change, press Re-plan in the Tickets
            tab.
          </p>
        ) : planReason !== null ? (
          <p className="text-sm break-words text-ink-muted">
            It can't be planned now: {planReason}{" "}
            <BlockerLink
              blocker={
                local && {
                  ...local,
                  go: () => {
                    onLeave(local.go);
                  },
                }
              }
            />
          </p>
        ) : null}
        <div className="flex flex-wrap items-center justify-end gap-2">
          <span
            role="status"
            className="mr-auto flex min-w-0 items-center gap-2 text-sm break-all text-ink-muted"
          >
            {work.step ? (
              <>
                <LoaderCircle
                  aria-hidden
                  className="size-4 shrink-0 motion-safe:animate-spin"
                />
                {work.step}
              </>
            ) : null}
          </span>
          <ReasonButton
            type="button"
            variant="outline"
            reason={work.step}
            onClick={onCancel}
          >
            {work.id !== null && !dirty ? "Close" : "Cancel"}
          </ReasonButton>
          <ReasonButton
            type="button"
            variant={planned ? "default" : "outline"}
            reason={
              first ??
              (work.id !== null && !dirty ? "Nothing changed yet" : null)
            }
            onClick={() => void save(false)}
          >
            {planned ? "Save" : "Save for later"}
          </ReasonButton>
          {planned ? null : (
            <ReasonButton
              type="button"
              reason={first ?? planReason}
              onClick={() => void save(true)}
            >
              Plan feature
            </ReasonButton>
          )}
        </div>
      </div>
    </form>
  );
}

function Count({ text, max }: { text: string; max: number }) {
  const line = counter(text, max);
  return line ? (
    <p className="text-xs text-ink-muted tabular-nums">{line}</p>
  ) : null;
}
