import { useState } from "react";

import type { ProjectDetail } from "@/entities/project";
import { cn } from "@/shared/lib";
import { Button } from "@/shared/ui";

import { SpecEditor } from "./SpecEditor";
import { UiSpecPart } from "./UiSpecPart";

export type SpecPart = "task" | "ui";
const PARTS = [
  ["task", "Task"],
  ["ui", "UI"],
] as const;

/** V2 · Spec tab: the task (CONTEXT.md), or the UI's images and spec (UI.md). */
export function SpecTab({
  project,
  active = true,
  part,
  onPart,
  onViewPlan,
}: {
  project: ProjectDetail;
  /** The Spec tab is open; it stays mounted behind the others. */
  active?: boolean;
  part: SpecPart;
  onPart: (part: SpecPart) => void;
  /** Planning… View: go to the Tickets tab. */
  onViewPlan: () => void;
}) {
  const [opened, setOpened] = useState(part === "ui");
  if (part === "ui" && !opened) {
    setOpened(true); // loaded when first shown, then kept, like the task
  }
  return (
    <>
      <div className="border-b px-6 py-2">
        <div
          role="group"
          aria-label="Part of the spec"
          className="inline-flex rounded-md border"
        >
          {PARTS.map(([value, label]) => (
            <Button
              key={value}
              variant={part === value ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={part === value}
              onClick={() => {
                onPart(value);
              }}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>
      {/* Both stay mounted, so switching never drops an edit that isn't saved yet. */}
      <div
        className={cn(
          "flex min-h-0 flex-1 flex-col",
          part !== "task" && "hidden",
        )}
      >
        <SpecEditor
          project={project}
          active={active && part === "task"}
          onViewPlan={onViewPlan}
        />
      </div>
      {opened ? (
        <div
          className={cn(
            "flex min-h-0 flex-1 flex-col",
            part !== "ui" && "hidden",
          )}
        >
          <UiSpecPart project={project.name} />
        </div>
      ) : null}
    </>
  );
}
