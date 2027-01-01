import { Button } from "@/shared/ui";

import type { WorkBlocker } from "../model/blocker";

/** The way to what a disabled Plan button waits for. */
export function BlockerLink({ blocker }: { blocker: WorkBlocker | null }) {
  return blocker?.link ? (
    <Button variant="link" size="sm" className="px-0" onClick={blocker.go}>
      {blocker.link}
    </Button>
  ) : null;
}
