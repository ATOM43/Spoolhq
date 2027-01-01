import { useState } from "react";

export type GroupBy = "status" | "feature";

const key = (project: string) => `spoolhq.tickets.group-by.${project}`;

/** Anything that isn't known counts as `status`. */
export const toGroupBy = (value: string | null): GroupBy =>
  value === "feature" ? value : "status";

function read(project: string): GroupBy {
  try {
    return toGroupBy(localStorage.getItem(key(project)));
  } catch {
    return "status";
  }
}

/** How a project's tickets are grouped, remembered on this computer. */
export function useGroupBy(project: string) {
  const [by, setBy] = useState(() => read(project));
  return [
    by,
    (next: GroupBy) => {
      setBy(next);
      try {
        localStorage.setItem(key(project), next);
      } catch {
        // Then it holds only until the list is opened again.
      }
    },
  ] as const;
}
