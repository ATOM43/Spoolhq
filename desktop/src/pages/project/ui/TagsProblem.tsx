import { TriangleAlert } from "lucide-react";

/** The amber bar under a project's header while tags of merged tickets aren't on GitHub. */
export function TagsProblem({ problem }: { problem: string | null }) {
  return problem ? (
    <div
      role="status"
      aria-label="Tags not on GitHub"
      className="flex items-center gap-x-3 bg-warning/10 px-6 py-2 text-sm"
    >
      <TriangleAlert aria-hidden className="size-4 shrink-0 text-warning" />
      <span className="min-w-0 flex-1 break-words">{problem}</span>
    </div>
  ) : null;
}
