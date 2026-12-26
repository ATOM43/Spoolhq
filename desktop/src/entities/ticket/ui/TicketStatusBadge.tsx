import { Hourglass } from "lucide-react";

import { cn } from "@/shared/lib";

import type { TicketStatus } from "../model/queries";
import { STATUS_LOOK } from "./status-look";

const QUEUED = {
  icon: <Hourglass aria-hidden />,
  tone: "text-warning",
  label: "Blocked · waits for its turn",
};

export function TicketStatusBadge({
  status,
  queued = false,
}: {
  status: TicketStatus;
  /** Blocked, and in the queue to be unblocked. */
  queued?: boolean;
}) {
  const { icon, tone, label } = queued ? QUEUED : STATUS_LOOK[status];
  return (
    <span
      data-status={status}
      className={cn(
        "inline-flex items-center gap-1.5 text-sm whitespace-nowrap [&_svg]:size-3.5",
        tone,
      )}
    >
      {icon}
      {label}
    </span>
  );
}
