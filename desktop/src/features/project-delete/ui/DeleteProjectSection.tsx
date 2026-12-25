import { Trash2 } from "lucide-react";
import { useRef, useState } from "react";

import { ReasonButton } from "@/shared/ui";

import { DeleteProjectDialog } from "./DeleteProjectDialog";

/** The end of the Settings tab. `busy` says why the project can't be deleted now. */
export function DeleteProjectSection({
  project,
  busy,
}: {
  project: string;
  busy: string | null;
}) {
  const [open, setOpen] = useState(false);
  const trigger = useRef<HTMLButtonElement>(null);
  return (
    <section
      aria-labelledby="delete-heading"
      className="flex flex-col items-start gap-3 border-t pt-6"
    >
      <h2 id="delete-heading" className="text-lg font-semibold">
        Delete project
      </h2>
      <p className="text-sm text-ink-muted">
        Deletes the project's tickets, run history and worktrees; the repository
        stays unless you choose otherwise.
      </p>
      <ReasonButton
        ref={trigger}
        variant="outline"
        reason={busy}
        onClick={() => {
          setOpen(true);
        }}
      >
        <Trash2 aria-hidden />
        Delete project…
      </ReasonButton>
      {open ? (
        <DeleteProjectDialog
          project={project}
          returnFocus={trigger}
          onClose={() => {
            setOpen(false);
          }}
        />
      ) : null}
    </section>
  );
}
