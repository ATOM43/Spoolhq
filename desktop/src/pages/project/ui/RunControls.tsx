import {
  CircleAlert,
  CirclePause,
  CircleSlash,
  LoaderCircle,
  Play,
  Square,
  StepForward,
} from "lucide-react";
import { useState } from "react";

import { ResumeOrDiscard } from "@/features/interrupted-run";
import { useStartCheck } from "@/features/project-commands";
import {
  openProjectSettings,
  OpenSettingsLink,
  useStartBlocker,
} from "@/features/settings";
import { useProject, useProjectBlocker } from "@/entities/project";
import { Button, ConfirmDialog, ReasonButton } from "@/shared/ui";

import { useRunAction, type RunAction } from "../model/run";
import type { PanelState } from "../model/state";

/** V2 header, row 2 right: the run controls for the project's state. */
export function RunControls({
  project,
  state,
  usage,
  offline,
}: {
  project: string;
  state: PanelState;
  usage: string | null;
  /** Why every control is disabled (the daemon is gone), or null. */
  offline: string | null;
}) {
  const action = useRunAction(project);
  const startCheck = useStartCheck(project);
  const noCommands = useProject(project).data?.idle?.code === "no_commands";
  const [confirmCancel, setConfirmCancel] = useState(false);
  const busy = action.isPending ? "Waiting for the daemon to answer" : null;
  const reason = offline ?? busy;
  const halted = useProjectBlocker(project);
  const agent = useStartBlocker(project);
  const startReason =
    offline ?? (state.kind === "idle" ? state.reason : (agent ?? busy));
  // Run all also takes the tickets that wait to be unblocked.
  const allReason =
    state.kind === "idle" && state.queued
      ? (offline ?? agent ?? busy)
      : startReason;
  const run = (what: RunAction) => {
    action.mutate(what);
  };
  const cancel = (
    <>
      <ReasonButton
        variant="outline"
        reason={reason}
        onClick={() => {
          setConfirmCancel(true);
        }}
      >
        <Square aria-hidden />
        Cancel
      </ReasonButton>
      <ConfirmDialog
        open={confirmCancel}
        title={`Cancel ${"ticket" in state ? state.ticket : "the run"}?`}
        consequence={`The worktree is removed and the ticket returns to Ready. Finished attempts stay in git, and the ticket's history says how to get them back; work that isn't committed is lost.${usage ? ` Used so far: ${usage}.` : ""}`}
        action="Cancel run"
        destructive
        onCancel={() => {
          setConfirmCancel(false);
        }}
        onConfirm={() => {
          setConfirmCancel(false);
          run("cancel");
        }}
      />
    </>
  );

  return (
    <div className="flex flex-wrap items-center justify-end gap-2">
      {state.kind === "running" ? (
        <>
          <span className="flex items-center gap-1.5 text-sm text-accent">
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
            {[
              state.what,
              state.attempt > 1 ? `attempt ${String(state.attempt)}` : null,
              state.progress,
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
          <ReasonButton
            variant="outline"
            reason={reason}
            onClick={() => {
              run("pause");
            }}
          >
            <CirclePause aria-hidden />
            Pause
          </ReasonButton>
          {cancel}
        </>
      ) : state.kind === "paused" || state.kind === "paused_limit" ? (
        <>
          <span className="flex items-center gap-1.5 text-sm text-warning">
            <CirclePause aria-hidden className="size-4" />
            Paused {state.ticket}
            {state.reason ? ` · ${state.reason}` : ""}
            {state.kind === "paused_limit" && state.resumesAt
              ? ` · resumes ${state.resumesAt}`
              : ""}
          </span>
          <ReasonButton
            reason={offline ?? halted ?? busy}
            onClick={() => {
              run("resume");
            }}
          >
            <Play aria-hidden />
            {state.kind === "paused_limit" ? "Resume now" : "Resume"}
          </ReasonButton>
          {cancel}
        </>
      ) : state.kind === "interrupted" ? (
        <>
          <span className="flex items-center gap-1.5 text-sm text-warning">
            <CircleAlert aria-hidden className="size-4" />
            Interrupted {state.ticket}
            {state.reason ? ` · ${state.reason}` : ""}
          </span>
          <ResumeOrDiscard
            project={project}
            runId={state.runId}
            ticket={state.ticket}
            offline={offline}
          />
        </>
      ) : (
        <>
          {state.kind === "idle" ? (
            <span className="flex items-center gap-1.5 text-sm text-ink-muted">
              <CircleSlash aria-hidden className="size-4" />
              Idle
            </span>
          ) : state.after ? (
            <span className="text-sm text-ink-muted">{state.after}</span>
          ) : null}
          <ReasonButton
            reason={startReason}
            onClick={() => {
              startCheck.ask(() => {
                run("next");
              });
            }}
          >
            <StepForward aria-hidden />
            Run next{state.kind === "ready" ? ` (${state.next})` : ""}
          </ReasonButton>
          <ReasonButton
            variant="outline"
            reason={allReason}
            onClick={() => {
              startCheck.ask(() => {
                run("all");
              });
            }}
          >
            <Play aria-hidden />
            Run all
          </ReasonButton>
          <OpenSettingsLink reason={startReason} />
          {noCommands ? (
            <Button
              variant="link"
              size="sm"
              className="px-0"
              onClick={openProjectSettings}
            >
              Open Settings
            </Button>
          ) : null}
          {startCheck.dialog}
        </>
      )}
      {action.error ? (
        <p
          role="alert"
          className="w-full text-right text-sm wrap-anywhere whitespace-pre-line text-danger"
        >
          {action.error.message}
        </p>
      ) : null}
    </div>
  );
}
