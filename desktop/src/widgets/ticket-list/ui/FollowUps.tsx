import { ChevronRight, LoaderCircle, RotateCw } from "lucide-react";

import { ProblemRow, useFollowUps } from "@/entities/run";
import { Button } from "@/shared/ui";

/** The edge cases the reviews of merged tickets let through, collapsed; nothing without any. */
export function FollowUps({
  project,
  onOpen,
}: {
  project: string;
  onOpen: (id: string) => void;
}) {
  const found = useFollowUps(project);
  if (found.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Loading follow-ups…
      </p>
    );
  }
  if (found.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-danger">
          Couldn't load the follow-ups: {found.error.message}
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void found.refetch()}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  const { items } = found.data;
  if (items.length === 0) {
    return null;
  }
  return (
    <details className="group text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-1 font-medium">
        <ChevronRight aria-hidden className="size-3.5 group-open:rotate-90" />
        Follow-ups ({items.length})
      </summary>
      <ul
        aria-label="Follow-ups"
        className="mt-2 flex flex-col divide-y rounded-md border"
      >
        {items.map((item, index) => (
          <ProblemRow
            key={index}
            problem={{ ...item, weight: "edge" }}
            action={
              <Button
                variant="link"
                size="sm"
                className="px-0"
                aria-label={`Open ${item.ticket_id}`}
                onClick={() => {
                  onOpen(item.ticket_id);
                }}
              >
                {item.ticket_id}
              </Button>
            }
          />
        ))}
      </ul>
    </details>
  );
}
