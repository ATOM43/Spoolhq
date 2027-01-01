import {
  CircleAlert,
  CircleX,
  Info,
  PencilLine,
  RotateCw,
  ScanText,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";

import {
  useCancelDescription,
  useConfirmContext,
  useStartDescription,
  type ContextView,
} from "@/entities/project";
import { OpenSettingsLink, usePlannerBlocker } from "@/features/settings";
import { Button, ConfirmDialog, ReasonButton } from "@/shared/ui";

import type { Draft } from "../model/autosave";
import { saveBlocker } from "../model/plan";
import { stepLine } from "../model/steps";
import { BesideText } from "./BesideText";
import { ConfirmText } from "./ConfirmText";
import { Offer, Working } from "./Drafting";

const CANCELLED = "Cancelled, nothing was changed";

/**
 * Over the editor of a project that was there before SpoolHQ: the offer to describe it from
 * its code, the job while it works, and the bar of a text that waits to be confirmed. Nothing
 * for any other project.
 */
export function ContextPanel({
  project,
  view,
  draft,
  active,
  onWrite,
  onConflict,
}: {
  project: string;
  view: ContextView;
  draft: Draft;
  /** The task part of the Spec tab is open. */
  active: boolean;
  /** Puts the cursor into the editor. */
  onWrite: () => void;
  /** Moves the focus to the editor's conflict. */
  onConflict: () => void;
}) {
  const start = useStartDescription(project);
  const cancel = useCancelDescription(project);
  const confirm = useConfirmContext(project);
  const planner = usePlannerBlocker(project);
  const [replacing, setReplacing] = useState(false);
  // "Write it myself": closes the offer until the tab is opened again.
  const [closed, setClosed] = useState(false);
  // The failed or cancelled job that the user has dealt with.
  const [done, setDone] = useState<number | null>(null);
  const { job } = view;
  const running = job?.state === "running" ? job : null;
  const over = job !== null && job.run_id !== done ? job : null;
  const [wasActive, setWasActive] = useState(active);
  if (active !== wasActive) {
    setWasActive(active);
    setClosed(false);
    if (job?.state === "cancelled") {
      setDone(job.run_id);
    }
  }

  const blank = draft.text.trim() === "";
  // The starter text counts as empty, as long as the editor shows what the daemon judged.
  const empty =
    view.state === "missing" &&
    (blank || (draft.state === "saved" && draft.etag === view.etag));
  const failed = view.offered && over?.state === "failed" ? over : null;
  const cancelled = view.offered && over?.state === "cancelled";
  const waits = view.state === "unconfirmed" && !blank;
  const unsaved = saveBlocker(draft.state);
  const blocker = start.isPending ? "Starting…" : (unsaved ?? planner);
  const cancelling =
    cancel.isPending ||
    (running !== null && cancel.data?.run_id === running.run_id);
  const heading = view.described
    ? "Drafted from the code. Read it, correct it, then confirm."
    : // Agents get this one already, so the bar doesn't say that none sees it (decision 962).
      "This text isn't confirmed yet. It is only on this machine.";

  const describe = () => {
    confirm.reset();
    if (view.edited) {
      setReplacing(true);
    } else {
      start.mutate(false);
    }
  };
  const write = () => {
    setClosed(true);
    setDone(job?.run_id ?? null);
    start.reset();
    onWrite();
  };

  // A control that had the focus is gone or disabled after each step: the panel takes it, so
  // the keyboard goes on from here, or the conflict that has to be solved first.
  const panel = useRef<HTMLDivElement>(null);
  const step = [
    running?.run_id ?? (waits ? "waits" : empty && !closed ? "offer" : "none"),
    ...[start.status, cancel.status, confirm.status, draft.conflict !== null],
  ].join();
  const lastStep = useRef(step);
  useEffect(() => {
    if (lastStep.current === step) {
      return;
    }
    lastStep.current = step;
    // The panel may have it from the step before: a confirmation first waits, then conflicts.
    const at = document.activeElement;
    const lost = at === document.body || at === panel.current;
    if (active && lost && !document.querySelector("dialog[open]")) {
      if (draft.conflict !== null) {
        onConflict();
      } else {
        panel.current?.focus();
      }
    }
  });

  const said = running
    ? cancelling
      ? "Cancelling…"
      : stepLine(running)
    : cancelled
      ? CANCELLED
      : waits
        ? heading
        : "";
  const offer = empty && view.offered && !closed && failed === null;
  const notes =
    job?.state === "succeeded" && (view.described || job.kept) ? job.notes : [];
  return (
    <div
      ref={panel}
      role="group"
      aria-label="Description of the project"
      tabIndex={-1}
      className="outline-none"
    >
      <p role="status" className="sr-only">
        {said}
      </p>
      <div className="flex flex-col gap-2 border-b px-6 py-3 empty:hidden">
        {running ? (
          <Working
            job={running}
            cancelling={cancelling}
            onCancel={() => {
              cancel.mutate();
            }}
          />
        ) : null}
        {running && cancel.isError ? (
          <Problem text={`Couldn't cancel: ${cancel.error.message}`} />
        ) : null}
        {!running && failed ? (
          <Row
            alert
            icon={<CircleX aria-hidden className="text-danger" />}
            text={`Couldn't describe the project: ${failed.error ?? "unknown error"}`}
          >
            <ReasonButton
              variant="outline"
              size="sm"
              reason={blocker}
              onClick={describe}
            >
              <RotateCw aria-hidden />
              Try again
            </ReasonButton>
            <OpenSettingsLink reason={blocker} project={project} />
            <Button variant="outline" size="sm" onClick={write}>
              <PencilLine aria-hidden />
              Write it myself
            </Button>
          </Row>
        ) : null}
        {!running && cancelled ? (
          <Note text={CANCELLED} /> // announced by the status above
        ) : null}
        {!running && start.isError ? (
          <Problem text={`Couldn't start: ${start.error.message}`} />
        ) : null}
        {!running && offer ? (
          <Offer
            project={project}
            view={view}
            reason={blocker}
            onDescribe={describe}
            onWrite={write}
          />
        ) : null}
        {!running && waits ? (
          <>
            <Row
              icon={<TriangleAlert aria-hidden className="text-warning" />}
              text={heading}
            >
              {view.offered && failed === null ? (
                <>
                  <OpenSettingsLink reason={blocker} project={project} />
                  <ReasonButton
                    variant="outline"
                    size="sm"
                    reason={confirm.isPending ? "Confirming…" : blocker}
                    onClick={describe}
                  >
                    <ScanText aria-hidden />
                    Draft again
                  </ReasonButton>
                </>
              ) : null}
              <ConfirmText
                view={view}
                blocker={start.isPending ? "Starting…" : unsaved}
                pending={confirm.isPending}
                error={confirm.error?.message ?? null}
                onConfirm={() => {
                  confirm.mutate(draft.etag, {
                    onError: (error) => {
                      if (draft.conflictFrom(error)) {
                        confirm.reset();
                      }
                    },
                  });
                }}
                onForget={confirm.reset}
              />
            </Row>
            {confirm.isError && view.commits_to === null ? (
              <Problem text={`Couldn't confirm: ${confirm.error.message}`} />
            ) : null}
            {notes.map((note, index) => (
              <Note key={index} text={note} />
            ))}
            <BesideText view={view} />
          </>
        ) : null}
      </div>
      <ConfirmDialog
        open={replacing}
        title="Replace your text with a new draft?"
        consequence="Your changes are lost."
        action="Draft again"
        keep="Cancel"
        destructive
        onCancel={() => {
          setReplacing(false);
        }}
        onConfirm={() => {
          setReplacing(false);
          start.mutate(true);
        }}
      />
    </div>
  );
}

function Row({
  icon,
  text,
  alert = false,
  children,
}: {
  icon: ReactNode;
  text: string;
  alert?: boolean;
  children: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm [&_svg]:size-4 [&_svg]:shrink-0">
      {icon}
      <span
        role={alert ? "alert" : undefined}
        className="min-w-0 flex-1 basis-60 break-words"
      >
        {text}
      </span>
      {children}
    </div>
  );
}

function Note({ text }: { text: string }) {
  return (
    <p className="flex items-start gap-2 text-sm text-ink-muted">
      <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0 break-words">{text}</span>
    </p>
  );
}

function Problem({ text }: { text: string }) {
  return (
    <p role="alert" className="flex items-start gap-2 text-sm text-danger">
      <CircleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0 break-words whitespace-pre-line">{text}</span>
    </p>
  );
}
