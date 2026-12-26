import { Bot } from "lucide-react";

import { ResolutionChanges, sentBack, type RunDetail } from "@/entities/run";

const NOTE = "unblock note";

const onlyNote = (found: RunDetail["resolutions"][number]) =>
  found.changes[0]?.what === NOTE || sentBack(found);

/** What the block resolver did before the attempt in view (T117), opening to the text. A
 * changed ticket stays changed for the whole run. A note goes to the next attempt only, and
 * again to the one that repeats it after an interruption; work sent back (T129) is a note
 * too. */
export function ResolverLine({
  run,
  attempt,
  resolutions,
}: {
  run: Pick<RunDetail, "id" | "attempts">;
  attempt: number | null;
  resolutions: RunDetail["resolutions"] | undefined;
}) {
  if (attempt === null) {
    return null;
  }
  const gotNote = (after: number) =>
    run.attempts.every(
      (a) =>
        a.number <= after || a.number >= attempt || a.status === "interrupted",
    );
  const found = resolutions?.findLast(
    (r) =>
      r.run_id === run.id &&
      r.status === "applied" &&
      r.attempt < attempt &&
      (!onlyNote(r) || gotNote(r.attempt)),
  );
  if (!found) {
    return null;
  }
  const isNote = onlyNote(found);
  return (
    <details className="border-b px-6 py-2 text-sm">
      <summary className="cursor-pointer font-medium text-warning">
        <Bot aria-hidden className="mr-1 inline size-4" />
        {sentBack(found)
          ? "The resolver sent the work back"
          : isNote
            ? "The resolver sent this attempt a note"
            : "SpoolHQ's resolver changed this ticket before this attempt"}
      </summary>
      <div className="mt-2 flex max-h-80 flex-col gap-2 overflow-y-auto">
        {isNote ? (
          <p className="break-words whitespace-pre-wrap">
            {found.changes[0]?.after}
          </p>
        ) : (
          <ResolutionChanges changes={found.changes} />
        )}
      </div>
    </details>
  );
}
