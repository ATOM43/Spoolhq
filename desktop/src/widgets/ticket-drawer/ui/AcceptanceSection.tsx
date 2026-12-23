import { CircleSlash } from "lucide-react";

import type { TicketDetail } from "@/entities/ticket";

/** The ticket's acceptance cases on the default branch: the tests it is judged by,
 * which the user may edit before it runs and the implementer may not. */
export function AcceptanceSection({
  acceptance,
  branch,
}: {
  acceptance: TicketDetail["acceptance"];
  branch: string;
}) {
  if (!acceptance) {
    return (
      <p className="text-sm text-ink-muted">
        None yet. A planned ticket gets them when its plan is approved.
      </p>
    );
  }
  const count = `${String(acceptance.cases)} ${acceptance.cases === 1 ? "case" : "cases"}`;
  const left = acceptance.withdrawn.length;
  const withdrawn =
    left === 0
      ? ""
      : left === acceptance.cases
        ? ", all withdrawn,"
        : `, ${String(left)} withdrawn,`;
  return (
    <div className="flex flex-col gap-2">
      <p className="text-sm">
        {count}
        {withdrawn} in{" "}
        <code className="font-mono text-xs">{acceptance.path}</code> on {branch}
        . Edit that file before the ticket runs; the implementer can't change
        it.
      </p>
      {acceptance.error ? (
        <p role="alert" className="text-sm text-danger">
          The file is invalid, so the ticket can't run: {acceptance.error}
        </p>
      ) : null}
      {left > 0 ? (
        <div className="text-sm">
          <p>
            SpoolHQ won't run these cases, so the reviewer judges their items.
            Fix a case in the file to bring it back.
          </p>
          <ul aria-label="Withdrawn cases" className="flex flex-col gap-1">
            {acceptance.withdrawn.map((found, index) => (
              <li key={index} className="flex items-start gap-1.5">
                <CircleSlash
                  aria-hidden
                  className="mt-0.5 size-4 shrink-0 text-warning"
                />
                <span className="min-w-0 break-words">
                  <span className="font-medium">Withdrawn</span> · {found.case}{" "}
                  (item {found.item}): {found.reason}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {acceptance.declined.length > 0 ? (
        <div className="text-sm">
          <p>
            No case checks these items, so the acceptance gate reports them as
            not checked; the reviewer still does:
          </p>
          <ul className="list-disc pl-5">
            {acceptance.declined.map((item) => (
              <li key={item.item}>
                Item {item.item}: {item.reason}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <pre className="max-h-80 overflow-auto rounded-sm bg-surface-sunken p-2 font-mono text-xs whitespace-pre">
        {acceptance.text}
      </pre>
    </div>
  );
}
