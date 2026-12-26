import { globProblem } from "../model/form";
import { PathRows } from "./PathRows";

/**
 * A draft's `allow_deletions`. The only route by which a ticket may delete, gut or skip a
 * test file, so a bad glob is fixed here, never dropped.
 */
export function DeletionGlobs({
  globs,
  onChange,
}: {
  globs: readonly string[];
  onChange: (globs: string[]) => void;
}) {
  return (
    <PathRows
      legend="Test files it may delete"
      hint={
        globs.length === 0
          ? "None: the test guard blocks every test deletion, removed test and skip marker."
          : "Path globs from a folder, like backend/tests/test_items*.py. Matching files may be deleted, lose tests or gain skip markers."
      }
      noun="glob"
      paths={globs}
      problemOf={globProblem}
      onChange={onChange}
    />
  );
}
