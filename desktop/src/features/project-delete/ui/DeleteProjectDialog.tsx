import { CircleAlert, LoaderCircle, TriangleAlert } from "lucide-react";
import { useEffect, useId, useState, type RefObject } from "react";

import { Button, ConfirmDialog, Field, Input } from "@/shared/ui";

import { useDeleteProject, useDeletion, type Deletion } from "../model/api";

const count = (n: number, one: string) =>
  `${String(n)} ${one}${n === 1 ? "" : "s"}`;

const contentsOf = ({ tickets, worktrees }: Deletion) =>
  worktrees === 0
    ? `${count(tickets, "ticket")} and the run history`
    : `${count(tickets, "ticket")}, the run history and ${count(worktrees, "worktree")} with work that isn't merged`;

/** What would be lost with the repository. */
function warningsOf(deletion: Deletion): string[] {
  const { uncommitted, has_remote, unpushed } = deletion;
  const warnings: string[] = [];
  if (uncommitted === null) {
    warnings.push("Couldn't check for uncommitted files");
  } else if (uncommitted > 0) {
    warnings.push(count(uncommitted, "uncommitted or untracked file"));
  }
  if (!has_remote) {
    warnings.push("No remote: the commits exist only in this folder");
  } else if (unpushed === null) {
    warnings.push("Couldn't check for commits that no remote has");
  } else if (unpushed > 0) {
    warnings.push(`${count(unpushed, "commit")} that no remote has`);
  }
  return warnings;
}

/** Asks before deleting `project`; mount it to open it. */
export function DeleteProjectDialog({
  project,
  returnFocus,
  onClose,
}: {
  project: string;
  /** Gets the focus back when the dialog closes: it unmounts, so the browser doesn't. */
  returnFocus: RefObject<HTMLElement | null>;
  onClose: () => void;
}) {
  useEffect(
    () => () => {
      returnFocus.current?.focus();
    },
    [returnFocus],
  );
  const id = useId();
  const deletion = useDeletion(project);
  const remove = useDeleteProject(project);
  const [withRepo, setWithRepo] = useState(false);
  const [typed, setTyped] = useState("");
  const data = deletion.data;
  const blocked = remove.isPending
    ? "Deleting…"
    : !data
      ? "See what would be deleted first"
      : withRepo && typed !== project
        ? "Type the project's name first"
        : null;
  return (
    <ConfirmDialog
      open
      title={`Delete ${project}?`}
      consequence="This can't be undone. Merged commits, tags, ClickUp tasks and pull requests aren't touched."
      action={withRepo ? "Delete project and repository" : "Delete project"}
      keep="Keep project"
      blocked={blocked}
      destructive
      onCancel={onClose}
      onConfirm={() => {
        remove.mutate(withRepo);
      }}
    >
      <div className="mt-4 flex flex-col gap-4 text-sm">
        {deletion.isPending ? (
          <p className="flex items-center gap-2 text-ink-muted">
            <LoaderCircle aria-hidden className="size-4 animate-spin" />
            Looking at what would be deleted…
          </p>
        ) : null}
        {deletion.isError ? (
          <div role="alert" className="flex flex-col items-start gap-2">
            <p className="text-danger">
              Couldn't see what would be deleted: {deletion.error.message}
            </p>
            <Button
              variant="outline"
              size="sm"
              onClick={() => void deletion.refetch()}
            >
              Retry
            </Button>
          </div>
        ) : null}
        {data ? (
          <>
            <dl className="flex flex-col gap-3">
              <div>
                <dt className="font-medium">Workspace: deleted</dt>
                <dd>
                  <code className="font-mono text-xs break-all">
                    {data.workspace}
                  </code>
                  <p className="text-ink-muted">{contentsOf(data)}</p>
                </dd>
              </div>
              <div>
                <dt className="font-medium">
                  Repository: {withRepo ? "deleted" : "stays"}
                </dt>
                <dd>
                  <code className="font-mono text-xs break-all">
                    {data.repo ?? "unknown, project.yaml can't be read"}
                  </code>
                  {data.kept > 0 ? (
                    <p className="text-ink-muted">
                      {count(data.kept, "cancelled or discarded run")} kept in
                      it: deleted
                    </p>
                  ) : null}
                </dd>
              </div>
            </dl>
            <div className="flex flex-col gap-1">
              <label className="flex items-center gap-2 has-disabled:text-ink-muted">
                <input
                  type="checkbox"
                  className="size-4 accent-accent"
                  checked={withRepo}
                  disabled={data.repo_problem !== null || remove.isPending}
                  aria-describedby={data.repo_problem ? `${id}-why` : undefined}
                  onChange={(event) => {
                    setWithRepo(event.target.checked);
                  }}
                />
                Also delete the repository folder
              </label>
              {data.repo_problem ? (
                <p id={`${id}-why`} className="text-ink-muted">
                  Not possible: {data.repo_problem}
                </p>
              ) : null}
            </div>
            {withRepo ? (
              <>
                {warningsOf(data).map((warning) => (
                  <p key={warning} className="flex items-center gap-2">
                    <TriangleAlert
                      aria-hidden
                      className="size-4 shrink-0 text-warning"
                    />
                    <span className="sr-only">Warning: </span>
                    {warning}
                  </p>
                ))}
                <Field
                  id={`${id}-name`}
                  label={`Type ${project} to delete the repository`}
                >
                  <Input
                    id={`${id}-name`}
                    value={typed}
                    autoComplete="off"
                    onChange={(event) => {
                      setTyped(event.target.value);
                    }}
                  />
                </Field>
              </>
            ) : null}
          </>
        ) : null}
        {remove.isError ? (
          <p role="alert" className="flex items-center gap-2 text-danger">
            <CircleAlert aria-hidden className="size-4 shrink-0" />
            Not deleted: {remove.error.message}
          </p>
        ) : null}
      </div>
    </ConfirmDialog>
  );
}
