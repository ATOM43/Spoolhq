import { LoaderCircle, RotateCw } from "lucide-react";
import { useCallback, useState } from "react";

import {
  useFeature,
  type BriefKind,
  type SavedBrief,
} from "@/entities/feature";
import { useGeneratePlan } from "@/entities/plan";
import {
  Button,
  ConfirmDialog,
  Dialog,
  ReasonButton,
  showToast,
} from "@/shared/ui";

import type { WorkBlocker } from "../model/blocker";
import { BriefForm } from "./BriefForm";
import { BriefView } from "./BriefView";

interface Props {
  project: string;
  /** What is open: new work, maybe of a kind, or a saved brief; null when closed. */
  open: { feature: string | null; kind?: BriefKind } | null;
  /** Why this brief can't be planned now, as far as the app knows. */
  blockerFor: (id: string | null, kind: BriefKind) => WorkBlocker | null;
  /** The plan of the whole product, where it may still be made, and why not now. */
  everything: { blocker: string | null } | null;
  onClose: () => void;
  /** Open new work in place of a brief. */
  onNew: (kind: BriefKind) => void;
  /** Saved or planned: show the tickets. */
  onDone: () => void;
}

/** Describe new work, or read and change a brief. Closing asks when something would get lost. */
export function NewWorkDialog(props: Props) {
  const { project, open, onClose } = props;
  const [guard, setGuard] = useState({ dirty: false, busy: false });
  const [leaving, setLeaving] = useState<{ go: () => void } | null>(null);
  const leave = useCallback(
    (go: () => void) => {
      const now = () => {
        setGuard({ dirty: false, busy: false });
        onClose();
        go();
      };
      if (guard.busy) {
        return;
      }
      if (guard.dirty) {
        setLeaving({ go: now });
      } else {
        now();
      }
    },
    [guard, onClose],
  );
  const cancel = () => {
    leave(() => undefined);
  };
  const feature = open?.feature ?? null;
  return (
    <>
      <Dialog
        open={open !== null}
        title={feature === null ? "New work" : `Brief of ${feature}`}
        closable={!guard.dirty && !guard.busy}
        onEscape={cancel}
        onClose={() => {
          setGuard({ dirty: false, busy: false });
          onClose();
        }}
        className="max-w-2xl"
      >
        {open === null ? null : feature === null ? (
          <div className="flex flex-col gap-3">
            <BriefForm
              project={project}
              opened={null}
              kind={open.kind ?? "feature"}
              blockerFor={props.blockerFor}
              onGuard={setGuard}
              onCancel={cancel}
              onLeave={leave}
              onSaved={props.onDone}
            />
            {props.everything ? (
              <Everything
                project={project}
                blocker={props.everything.blocker}
                onLeave={leave}
                onDone={props.onDone}
              />
            ) : null}
          </div>
        ) : (
          <Opened
            key={feature}
            {...props}
            id={feature}
            onGuard={setGuard}
            onCancel={cancel}
            onLeave={leave}
          />
        )}
      </Dialog>
      <ConfirmDialog
        open={leaving !== null}
        title="Close without saving?"
        consequence="What you typed and the screenshots that weren't added are lost."
        action="Discard changes"
        destructive
        onCancel={() => {
          setLeaving(null);
        }}
        onConfirm={() => {
          setLeaving(null);
          leaving?.go();
        }}
      />
    </>
  );
}

function Opened({
  project,
  id,
  blockerFor,
  onGuard,
  onCancel,
  onLeave,
  onNew,
  onDone,
}: Props & {
  id: string;
  onGuard: (guard: { dirty: boolean; busy: boolean }) => void;
  onCancel: () => void;
  onLeave: (go: () => void) => void;
}) {
  const brief = useFeature(project, id);
  // What the form started from: a later answer never replaces what is typed.
  const [form, setForm] = useState<SavedBrief | null>(null);
  if (form === null && brief.data && !brief.isFetching) {
    const { feature } = brief.data;
    if (feature.edit_blocked === null && feature.text !== null) {
      setForm(brief.data);
    }
  }
  if (form !== null) {
    return (
      <BriefForm
        project={project}
        opened={form}
        kind={form.feature.kind}
        blockerFor={blockerFor}
        onGuard={onGuard}
        onCancel={onCancel}
        onLeave={onLeave}
        onSaved={onDone}
      />
    );
  }
  if (brief.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="break-words text-danger">
          Couldn't load {id}: {brief.error.message}
        </p>
        <span className="flex gap-2">
          <Button variant="outline" onClick={() => void brief.refetch()}>
            <RotateCw aria-hidden />
            Retry
          </Button>
          <Button variant="outline" onClick={onCancel}>
            Close
          </Button>
        </span>
      </div>
    );
  }
  const feature = brief.data?.feature;
  // Editable, as it was at the last look: the present text comes first.
  const stale = feature?.edit_blocked === null && feature.text !== null;
  if (feature === undefined || stale) {
    return (
      <p className="flex items-center gap-2 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
        Loading {id}…
      </p>
    );
  }
  return <BriefView feature={feature} onNew={onNew} onClose={onCancel} />;
}

/** The plan of the whole product, for a project whose text was never planned. */
function Everything({
  project,
  blocker,
  onLeave,
  onDone,
}: {
  project: string;
  blocker: string | null;
  onLeave: (go: () => void) => void;
  onDone: () => void;
}) {
  const generate = useGeneratePlan(project);
  return (
    <div className="flex flex-wrap items-center gap-x-3 border-t pt-3 text-sm">
      <ReasonButton
        variant="link"
        size="sm"
        className="px-0"
        reason={blocker}
        onClick={() => {
          onLeave(() => {
            generate.mutate(null, {
              onError: (error) => {
                showToast(
                  `Couldn't start the planner: ${error.message}`,
                  "error",
                );
              },
            });
            onDone();
          });
        }}
      >
        Plan everything in CONTEXT.md instead
      </ReasonButton>
      {blocker ? (
        <span className="min-w-0 break-words text-ink-muted">{blocker}</span>
      ) : null}
    </div>
  );
}
