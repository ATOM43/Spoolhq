import { CircleCheck, Info, TriangleAlert } from "lucide-react";

import type { Inspection } from "../model/api";
import { Uncommitted } from "./Uncommitted";

/** Under the repo folder, for an existing repo: its state, its own agent settings,
 * and where SpoolHQ keeps its notes when the repo has its own. */
export function RepoNotices({ found }: { found: Inspection }) {
  return (
    <section
      aria-label="Repository"
      className="-mt-2 flex flex-col gap-2 text-sm [&_svg]:size-4 [&_svg]:shrink-0"
    >
      {found.clean ? (
        <p className="flex items-center gap-2 text-success">
          <CircleCheck aria-hidden />
          Clean · on {found.branch}
        </p>
      ) : (
        <Uncommitted entries={found.dirty} branch={found.branch} />
      )}
      {found.branch_notice ? (
        <p className="flex items-center gap-2 text-warning">
          <TriangleAlert aria-hidden />
          {found.branch_notice}
        </p>
      ) : null}
      {found.agent_settings.length > 0 ? (
        <p className="flex items-start gap-2">
          <Info aria-hidden className="mt-0.5 text-accent" />
          <span>
            This repo has its own agent settings (
            {found.agent_settings.join(", ")}). SpoolHQ ignores them during
            runs.
          </span>
        </p>
      ) : null}
      {found.notes_dir === "docs/spoolhq" ? (
        <p className="flex items-start gap-2">
          <Info aria-hidden className="mt-0.5 text-accent" />
          <span>
            SpoolHQ keeps its notes in docs/spoolhq. Your own notes files
            aren&apos;t changed.
          </span>
        </p>
      ) : null}
    </section>
  );
}
