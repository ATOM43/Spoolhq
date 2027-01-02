import { useId } from "react";

import { backendLabel } from "@/entities/agent";
import { describedBy, Field } from "@/shared/ui";

import { ENDPOINT_BACKEND, type RoleFields } from "../model/agents-form";
import { SELECT } from "./select";

const CLAUDE_HINT =
  "If the model doesn't have this level, Claude Code uses the next lower one.";
const CODEX_HINT =
  "Not every model has every level. Test shows whether it works.";

/** A role's effort level (T176): the model's default, or one that its backend has. */
export function EffortField({
  label,
  backend,
  levels,
  fields,
  endpoint,
  error,
  onChange,
}: {
  label: string;
  /** The role's backend, the default resolved. */
  backend: string;
  levels: string[];
  fields: RoleFields;
  /** It runs through a custom endpoint, which takes no level. */
  endpoint: boolean;
  error: string | null;
  onChange: (effort: string) => void;
}) {
  const id = useId();
  const title = backendLabel(backend).title;
  const reason = !endpoint
    ? null
    : fields.custom
      ? "A custom endpoint takes no effort level."
      : `${title} has a base URL under Advanced, and a custom endpoint takes no effort level.`;
  const dropped =
    fields.dropped && !levels.includes(fields.dropped)
      ? `${title} has no level ${fields.dropped}, so this is back to the model's default.`
      : null;
  return (
    <div className="flex flex-col gap-1.5">
      <Field
        id={id}
        label={label}
        hint={
          reason ?? (backend === ENDPOINT_BACKEND ? CODEX_HINT : CLAUDE_HINT)
        }
        error={error}
      >
        <select
          id={id}
          className={SELECT}
          value={endpoint ? "" : fields.effort}
          disabled={endpoint}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy(id)}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        >
          <option value="">Model's default</option>
          {levels.map((level) => (
            <option key={level} value={level}>
              {level}
            </option>
          ))}
        </select>
      </Field>
      {dropped && !endpoint ? (
        <p role="status" className="text-sm text-warning">
          {dropped}
        </p>
      ) : null}
    </div>
  );
}
