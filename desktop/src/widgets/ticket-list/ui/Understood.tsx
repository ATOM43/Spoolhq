import { ChevronRight, CircleHelp, Quote } from "lucide-react";

import type { Plan } from "@/entities/plan";
import { Button } from "@/shared/ui";

/** The entries as plain text, each with the parts of the task it rests on. */
function Entries({
  label,
  entries,
}: {
  label: string;
  entries: Plan["understood"];
}) {
  return (
    <ul aria-label={label} className="mt-1 flex flex-col gap-1 pl-6">
      {entries.map((entry, index) => (
        <li key={index} className="break-words">
          {entry.text}
          {entry.parts.map((part) => (
            <p key={part.part} className="text-xs text-ink-muted">
              {part.part}: {part.text}
            </p>
          ))}
        </li>
      ))}
    </ul>
  );
}

/** How the planner read the task, before anyone approves the plan: what it assumed is
 * open, what the task says is folded. Nothing without entries; it never blocks. */
export function Understood({
  entries,
  source,
  onOpenSource,
}: {
  entries: Plan["understood"];
  /** What the planner read: the link to it. */
  source: string;
  onOpenSource: () => void;
}) {
  if (entries.length === 0) {
    return null;
  }
  const assumed = entries.filter((entry) => entry.kind === "assumed");
  const stated = entries.filter((entry) => entry.kind !== "assumed");
  return (
    <section aria-label="What the planner understood" className="my-2">
      <p className="font-semibold">What the planner understood</p>
      {assumed.length > 0 ? (
        <>
          <p className="mt-1 flex items-center gap-2 font-medium">
            <CircleHelp aria-hidden className="size-4 shrink-0" />
            Assumed
          </p>
          <Entries label="Assumed" entries={assumed} />
        </>
      ) : null}
      {stated.length > 0 ? (
        <details className="group mt-1">
          <summary className="flex cursor-pointer list-none items-center gap-2 font-medium">
            <Quote aria-hidden className="size-4 shrink-0" />
            Stated in the task ({stated.length})
            <ChevronRight
              aria-hidden
              className="size-3.5 group-open:rotate-90"
            />
          </summary>
          <Entries label="Stated in the task" entries={stated} />
        </details>
      ) : null}
      <p className="mt-1 text-ink-muted">
        Something wrong? Correct the task and plan again.{" "}
        <Button
          variant="link"
          size="sm"
          className="h-auto p-0"
          onClick={onOpenSource}
        >
          {source}
        </Button>
      </p>
    </section>
  );
}
