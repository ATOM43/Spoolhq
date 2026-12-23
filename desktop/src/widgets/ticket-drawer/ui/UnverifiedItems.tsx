import { CircleQuestionMark } from "lucide-react";

import type { TicketDetail } from "@/entities/ticket";

/** The "Done when" items a ticket went on to the merge with though the review couldn't
 * verify them (T114), opening to each one's reason. Nothing when there are none. */
export function UnverifiedItems({
  items,
  merged,
}: {
  items: TicketDetail["unverified"] | undefined;
  merged: boolean;
}) {
  if (!items?.length) {
    return null;
  }
  const numbers = items.map((item) => item.index).join(", ");
  return (
    <details className="text-sm">
      <summary className="cursor-pointer font-medium text-warning">
        <CircleQuestionMark aria-hidden className="mr-1 inline size-4" />
        {merged ? "Merged with unverified items" : "Unverified items"}:{" "}
        {numbers}
      </summary>
      <ul className="mt-2 flex max-h-80 flex-col gap-3 overflow-y-auto">
        {items.map((item) => (
          <li
            key={item.index}
            className="flex flex-col gap-1 rounded-md border p-3"
          >
            <p className="font-medium break-words">
              {item.index}. {item.item}
            </p>
            <p className="break-words text-ink-muted">{item.reason}</p>
          </li>
        ))}
      </ul>
    </details>
  );
}
