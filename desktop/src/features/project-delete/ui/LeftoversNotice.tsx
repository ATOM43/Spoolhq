import { TriangleAlert } from "lucide-react";
import { useLocation, useNavigate } from "react-router";

import { Button } from "@/shared/ui";

import type { Leftovers } from "../model/api";

/** On Home after a deletion: the paths that are still there. */
export function LeftoversNotice() {
  const navigate = useNavigate();
  const state = useLocation().state as { leftovers?: Leftovers } | null;
  const leftovers = state?.leftovers;
  if (!leftovers) {
    return null;
  }
  return (
    <div
      role="alert"
      className="flex items-start gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"
    >
      <TriangleAlert
        aria-hidden
        className="mt-0.5 size-4 shrink-0 text-warning"
      />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="font-medium">
          Project {leftovers.name} deleted, but these are still there:
        </p>
        <ul>
          {leftovers.left.map((path) => (
            <li key={path} className="font-mono text-xs break-all">
              {path}
            </li>
          ))}
        </ul>
      </div>
      <Button
        variant="outline"
        size="sm"
        onClick={() => void navigate("/", { replace: true, state: null })}
      >
        Dismiss
      </Button>
    </div>
  );
}
