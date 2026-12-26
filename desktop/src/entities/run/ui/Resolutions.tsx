import { Bot, FilePenLine } from "lucide-react";

import type { Schemas } from "@/shared/api";

import { sentBack } from "../model/resolution";

type Resolution = Schemas["ResolutionView"];

function Side({ label, text }: { label: string; text: string | null }) {
  return (
    <div className="flex gap-2">
      <dt className="w-14 shrink-0 text-ink-muted">{label}</dt>
      <dd className="min-w-0 break-words whitespace-pre-wrap">
        {text ?? "(none)"}
      </dd>
    </div>
  );
}

/** Each item, case or note a resolution changed, before and after, as plain text. */
export function ResolutionChanges({
  changes,
}: {
  changes: Resolution["changes"];
}) {
  return changes.map((change) => (
    <div key={change.what} className="flex flex-col gap-1">
      <p className="font-medium">{change.what}</p>
      <dl className="flex flex-col gap-1">
        <Side label="Before" text={change.before} />
        <Side label="After" text={change.after} />
      </dl>
    </div>
  ));
}

/** What the block resolver did to a ticket (T95), as an icon and its label that open to
 * the list: each block, and every item, case or note it changed, before and after. The
 * mark stays for the ticket's life. Nothing for a ticket the resolver never acted on. */
export function Resolutions({
  resolutions,
}: {
  resolutions: readonly Resolution[] | undefined;
}) {
  if (!resolutions?.length) {
    return null;
  }
  const touched = resolutions.some(
    (found) => found.status === "applied" && !sentBack(found),
  );
  const Icon = touched ? FilePenLine : Bot;
  return (
    <details className="text-sm">
      <summary
        className={
          touched
            ? "cursor-pointer font-medium text-warning"
            : "cursor-pointer font-medium text-ink-muted"
        }
      >
        <Icon aria-hidden className="mr-1 inline size-4" />
        {touched
          ? "Changed by SpoolHQ's resolver"
          : resolutions.some(sentBack)
            ? "SpoolHQ's resolver sent the work back"
            : "SpoolHQ's resolver changed nothing"}
      </summary>
      <ul className="mt-2 flex max-h-80 flex-col gap-3 overflow-y-auto">
        {resolutions.map((found) => (
          <li
            key={`${String(found.run_id)}-${String(found.attempt)}`}
            className="flex flex-col gap-1 rounded-md border p-3"
          >
            <p className="font-medium">
              Run {found.run_id}, after attempt {found.attempt}:{" "}
              {sentBack(found) ? "sent the work back" : found.status}
              {found.commit ? (
                <code className="ml-2 font-mono text-xs text-ink-muted">
                  {found.commit.slice(0, 7)}
                </code>
              ) : null}
            </p>
            <p className="break-words text-ink-muted">
              Blocked on: {found.block}
            </p>
            <p className="break-words">Why: {found.reason}</p>
            <ResolutionChanges changes={found.changes} />
            {found.ignored.map((line) => (
              <p key={line} className="text-ink-muted">
                Ignored: {line}
              </p>
            ))}
          </li>
        ))}
      </ul>
    </details>
  );
}
