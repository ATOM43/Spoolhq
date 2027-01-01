import { ChevronDown, ChevronRight } from "lucide-react";
import type { ReactNode } from "react";

import { STATUS_LOOK, type TicketStatus } from "@/entities/ticket";

/** The tickets of one status. */
export function StatusGroup({
  status,
  count,
  open,
  onToggle,
  children,
}: {
  status: TicketStatus;
  count: number;
  open: boolean;
  /** Null: the group can't be collapsed. */
  onToggle: (() => void) | null;
  children: ReactNode;
}) {
  const { icon, tone, label } = STATUS_LOOK[status];
  const heading = (
    <span className="flex items-center gap-2">
      <span className={`flex items-center gap-1.5 [&_svg]:size-3.5 ${tone}`}>
        {icon}
        {label}
      </span>
      <span className="text-ink-muted">
        {count} {count === 1 ? "ticket" : "tickets"}
      </span>
    </span>
  );
  return (
    <tbody aria-label={label} data-group={status}>
      <tr className="border-t bg-surface-sunken text-xs">
        <th colSpan={9} scope="rowgroup" className="py-2 pl-3 font-medium">
          {onToggle ? (
            <button
              type="button"
              aria-expanded={open}
              onClick={onToggle}
              className="flex items-center gap-1"
            >
              {open ? (
                <ChevronDown aria-hidden className="size-3.5" />
              ) : (
                <ChevronRight aria-hidden className="size-3.5" />
              )}
              {heading}
            </button>
          ) : (
            heading
          )}
        </th>
      </tr>
      {open ? children : null}
    </tbody>
  );
}
