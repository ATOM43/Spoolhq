import { TriangleAlert } from "lucide-react";

import { useConfirmCommands, type Confirmation } from "@/entities/project";
import { ReasonButton } from "@/shared/ui";

/** The amber bar at the top of a project whose repository brings commands nobody has
 * confirmed: every value the first time, then only what changed. The values come from the
 * repository, so they are plain text, each in a box of its own. */
export function ConfirmCommands({
  project,
  confirmation,
}: {
  project: string;
  confirmation: Confirmation | null;
}) {
  const confirm = useConfirmCommands(project);
  if (confirmation === null) {
    return null;
  }
  const { first, changes, hash } = confirmation;
  return (
    <section
      aria-label="Commands to confirm"
      className="flex flex-col gap-2 bg-warning/10 px-6 py-3 text-sm"
    >
      <div className="flex items-start gap-3">
        <TriangleAlert
          aria-hidden
          className="mt-0.5 size-4 shrink-0 text-warning"
        />
        <div className="min-w-0 flex-1">
          <p className="font-medium">
            This project's commands come from its repository. Check them before
            anything runs.
          </p>
          <p className="text-ink-muted">
            These commands run code from this repository, so confirm only a
            repository you trust.
          </p>
        </div>
        <ReasonButton
          size="sm"
          reason={confirm.isPending ? "Confirming…" : null}
          onClick={() => {
            confirm.mutate(hash);
          }}
        >
          Confirm
        </ReasonButton>
      </div>
      {confirm.error ? (
        <p role="alert" className="text-danger">
          {confirm.error.message}
        </p>
      ) : null}
      <dl className="flex max-h-72 flex-col gap-2 overflow-auto">
        {changes.map((change) => (
          <div key={change.name} className="flex flex-wrap gap-x-3 gap-y-1">
            <dt className="w-64 shrink-0 font-mono text-xs break-all">
              {change.name}
            </dt>
            <dd className="flex min-w-0 flex-1 basis-80 flex-col gap-1">
              {first ? null : (
                <Value label="Before" text={change.before} none="not set" />
              )}
              <Value
                label={first ? null : "After"}
                text={change.after}
                none="removed"
              />
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Value({
  label,
  text,
  none,
}: {
  label: string | null;
  text: string | null;
  /** What to say when there is no value. */
  none: string;
}) {
  return (
    <div className="flex gap-2">
      {label ? (
        <span className="w-12 shrink-0 text-xs text-ink-muted">{label}</span>
      ) : null}
      {text === null ? (
        <em className="text-xs text-ink-muted">{none}</em>
      ) : (
        <pre className="max-h-32 min-w-0 flex-1 overflow-auto rounded-sm border bg-surface px-2 py-1 font-mono text-xs break-all whitespace-pre-wrap">
          {text}
        </pre>
      )}
    </div>
  );
}
