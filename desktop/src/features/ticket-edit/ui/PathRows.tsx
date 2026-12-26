import { Plus, X } from "lucide-react";
import { useId } from "react";

import { Button, describedBy, Input } from "@/shared/ui";

/** A list of repository paths: one row per entry with its own problem under it, an Add
 * button and a remove button per row. A bad entry is fixed here, never dropped. */
export function PathRows({
  legend,
  hint,
  noun,
  paths,
  problemOf,
  onChange,
}: {
  legend: string;
  hint: string;
  /** What one entry is, for the buttons' names: `glob`. */
  noun: string;
  paths: readonly string[];
  problemOf: (path: string) => string | null;
  onChange: (paths: string[]) => void;
}) {
  const id = useId();
  const name = noun.charAt(0).toUpperCase() + noun.slice(1);
  return (
    <fieldset
      className="flex flex-col gap-1.5"
      aria-describedby={describedBy(`${id}-hint`)}
    >
      <legend className="mb-1.5 text-sm font-medium">{legend}</legend>
      <p id={describedBy(`${id}-hint`)} className="text-sm text-ink-muted">
        {hint}
      </p>
      {paths.length > 0 ? (
        <ul className="flex flex-col gap-2">
          {paths.map((path, index) => {
            const row = `${id}-${String(index)}`;
            const problem = problemOf(path);
            return (
              // Rows are edited in place, so the index is their identity.
              <li key={index} className="flex flex-col gap-1">
                <div className="flex items-center gap-2">
                  <Input
                    id={row}
                    className="font-mono"
                    value={path}
                    aria-label={`${name} ${String(index + 1)}`}
                    aria-invalid={problem !== null}
                    aria-describedby={describedBy(row)}
                    onChange={(event) => {
                      onChange(
                        paths.map((p, i) =>
                          i === index ? event.target.value : p,
                        ),
                      );
                    }}
                  />
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    aria-label={`Remove ${noun} ${String(index + 1)}`}
                    onClick={() => {
                      onChange(paths.filter((_, i) => i !== index));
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
            onChange([...paths, ""]);
          }}
        >
          <Plus aria-hidden className="size-4" />
          Add {noun}
        </Button>
      </div>
    </fieldset>
  );
}
