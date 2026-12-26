import { OctagonX } from "lucide-react";
import { useState } from "react";

import { UnblockSeveralDialog } from "@/features/agent-note";
import { OpenSettingsLink, useProjectAgentBlocker } from "@/features/settings";
import { runsOneTicket, useCurrentRun } from "@/entities/run";
import type { Ticket } from "@/entities/ticket";
import { ReasonButton } from "@/shared/ui";

/** "N tickets are blocked" with **Unblock several**, once there are two or more. */
export function BlockedBar({
  project,
  tickets,
}: {
  project: string;
  tickets: readonly Ticket[];
}) {
  const blocked = tickets.filter((t) => t.meta.status === "blocked");
  return blocked.length < 2 ? null : (
    <Bar project={project} blocked={blocked} />
  );
}

function Bar({ project, blocked }: { project: string; blocked: Ticket[] }) {
  const [open, setOpen] = useState(false);
  const current = useCurrentRun(project).data;
  const agent = useProjectAgentBlocker(project);
  const waiting = blocked.filter((t) => !t.unblock_queued);
  const reason = runsOneTicket(current)
    ? "A run is already going"
    : waiting.length === 0
      ? "They all wait for their turn"
      : agent;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-lg border border-danger/40 bg-danger/10 px-3 py-2 text-sm">
      <OctagonX aria-hidden className="size-4 shrink-0 text-danger" />
      <span className="flex-1">
        {blocked.length} tickets are blocked
        {waiting.length < blocked.length
          ? ` · ${String(blocked.length - waiting.length)} in the queue`
          : ""}
      </span>
      <OpenSettingsLink reason={reason} project={project} />
      <ReasonButton
        variant="outline"
        size="sm"
        reason={reason}
        onClick={() => {
          setOpen(true);
        }}
      >
        Unblock several
      </ReasonButton>
      <UnblockSeveralDialog
        project={project}
        tickets={waiting}
        open={open}
        onClose={() => {
          setOpen(false);
        }}
      />
    </div>
  );
}
