import { Plus, X } from "lucide-react";
import { useId } from "react";

import { Button, describedBy, Input } from "@/shared/ui";

import { globProblem } from "../model/form";

/**
 * A draft's `allow_deletions`: one row per glob, each with its own problem under it,
 * an Add button and a remove button per row. The only route by which a ticket may
 * delete, gut or skip a test file, so a bad glob is fixed here, never dropped.
 */
export function DeletionGlobs({
  globs,
  onChange,
}: {
  globs: readonly string[];
  onChange: (globs: string[]) => void;
}) {
  const id = useId();
  return (
    <fieldset
      className="flex flex-col gap-1.5"
      aria-describedby={describedBy(`${id}-hint`)}
    >
      <legend className="mb-1.5 text-sm font-medium">
        Test files it may delete
      </legend>
      <p id={describedBy(`${id}-hint`)} className="text-sm text-ink-muted">
        {globs.length === 0
          ? "None: the test guard blocks every test deletion, removed test and skip marker."
          : "Path globs from a folder, like backend/tests/test_items*.py. Matching files may be deleted, lose tests or gain skip markers."}
      </p>
      {globs.length > 0 ? (
        <ul className="flex flex-col gap-2">
          {globs.map((glob, index) => {
            const row = `${id}-${String(index)}`;
            const problem = globProblem(glob);
            return (
              // Rows are edited in place, so the index is their identity.
              <li key={index} className="flex flex-col gap-1">
                <div className="flex items-center gap-2">
                  <Input
                    id={row}
                    className="font-mono"
                    value={glob}
                    aria-label={`Glob ${String(index + 1)}`}
                    aria-invalid={problem !== null}
                    aria-describedby={describedBy(row)}
                    onChange={(event) => {
                      onChange(
                        globs.map((g, i) =>
                          i === index ? event.target.value : g,
                        ),
                      );
                    }}
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Remove glob ${String(index + 1)}`}
                    onClick={() => {
                      onChange(globs.filter((_, i) => i !== index));
                    }}
                  >
                    <X aria-hidden className="size-4" />
                  </Button>
                </div>
                {problem ? (
                  <p
                    id={describedBy(row)}
                    role="alert"
                    className="text-sm text-danger"
                  >
                    {problem}
                  </p>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : null}
      <div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => {
            onChange([...globs, ""]);
          }}
        >
          <Plus aria-hidden className="size-4" />
          Add glob
        </Button>
      </div>
    </fieldset>
  );
}
