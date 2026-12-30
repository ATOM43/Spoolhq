import { CircleSlash, UserRound } from "lucide-react";

import type { Plan } from "@/entities/plan";

/** A never-blocking warning list: one link per ticket, opening its drawer,
 * and plain text for what is about the whole plan. */
export function WarningList({
  label,
  intro,
  warnings,
  onOpen,
}: {
  label: string;
  intro: string;
  warnings: Plan["warnings"];
  onOpen: (id: string) => void;
}) {
  if (warnings.length === 0) {
    return null;
  }
  return (
    <>
      <p className="mt-2">{intro}</p>
      <ul aria-label={label} className="mt-1 flex flex-col gap-1">
        {warnings.map((warning) => (
          <li key={warning.message} className="break-words">
            {warning.ticket_ids[0] ? (
              <button
                type="button"
                onClick={() => {
                  const first = warning.ticket_ids[0];
                  if (first) {
                    onOpen(first);
                  }
                }}
                className="text-left text-accent underline"
              >
                {warning.message}
              </button>
            ) : (
              warning.message
            )}
          </li>
        ))}
      </ul>
    </>
  );
}

/** What the plan is asked about once when it is compared with the task (T134). */
export function TaskWarnings({
  warnings,
  onOpen,
}: {
  warnings: Plan["warnings"];
  onOpen: (id: string) => void;
}) {
  const of = (code: string) => warnings.filter((w) => w.code === code);
  return (
    <>
      <WarningList
        label="Parts of the task without a check"
        intro="The planner didn't say which Done when item proves these parts of the task. You can still approve; check that a ticket covers them:"
        warnings={of("uncovered_part")}
        onOpen={onOpen}
      />
      <WarningList
        label="Interfaces without a check"
        intro="Some declared routes, commands or query parameters are in no Done when item. You can still approve; add an item that uses each:"
        warnings={of("untested_interface")}
        onOpen={onOpen}
      />
      <WarningList
        label="No value from the data"
        intro="Some tickets read data files, but no Done when item has a number from them. You can still approve; add one, such as a row count:"
        warnings={of("no_data_value")}
        onOpen={onOpen}
      />
      <WarningList
        label="Large tickets"
        intro="Some tickets may be too large for one session and one review. You can still approve; split them if a part works on its own:"
        warnings={of("large_ticket")}
        onOpen={onOpen}
      />
    </>
  );
}

/** The parts of the task that no ticket builds, with the planner's reason. */
export function NotBuilt({ parts }: { parts: Plan["not_built"] }) {
  if (parts.length === 0) {
    return null;
  }
  return (
    <>
      <p className="mt-2 font-semibold">Not built by this plan</p>
      <ul
        aria-label="Not built by this plan"
        className="mt-1 flex flex-col gap-1"
      >
        {parts.map((part) => {
          const person = part.why === "person";
          const Icon = person ? UserRound : CircleSlash;
          return (
            <li key={part.part} className="flex items-start gap-2">
              <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
              <span className="min-w-0 break-words">
                <span className="font-semibold">
                  {person ? "Only a person can do it" : "Out of scope"}
                </span>{" "}
                · {part.text}
                <span className="text-ink-muted"> · {part.note}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </>
  );
}
