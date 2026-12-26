import type { ReactNode } from "react";

/**
 * A disabled control with its reason in a tooltip shown on hover and on keyboard focus
 * (on a focusable wrapper, since a disabled control gets neither), as ReasonButton.
 * Give the control `aria-describedby` with `id`. CSS only: the CSP blocks inline styles.
 */
export function WithReason({
  id,
  reason,
  children,
}: {
  id: string;
  reason: string | null;
  children: ReactNode;
}) {
  if (!reason) {
    return children;
  }
  return (
    <span
      title={reason}
      tabIndex={0}
      className="group relative flex rounded-md outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50"
    >
      {children}
      <span
        id={id}
        role="tooltip"
        className="pointer-events-none absolute top-full left-0 z-50 mt-1 hidden rounded-md bg-ink px-2 py-1 text-xs font-medium whitespace-nowrap text-surface group-hover:block group-focus-visible:block"
      >
        {reason}
      </span>
    </span>
  );
}
