import { githubRepo } from "@/entities/project";
import { describedBy } from "@/shared/ui";

import { PLACES, type Form } from "../model/form";

/** "Where the plan is": in the repository, or only on this machine. */
export function PlanPlace({
  form,
  setForm,
  branch,
  error,
}: {
  form: Form;
  setForm: (form: Form) => void;
  /** An existing repository's branch, which gets the commit. */
  branch: string | undefined;
  error: string | null;
}) {
  const pushed =
    githubRepo(form.remote.trim()) === null ? "" : " and pushes it";
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1.5 text-sm font-medium">Where the plan is</legend>
      {PLACES.map(({ value, label, help }) => {
        const id = `project-plan-${value}`;
        return (
          <div key={value} className="flex items-start gap-2 text-sm">
            <input
              type="radio"
              name="project-plan"
              id={id}
              checked={form.plan === value}
              aria-describedby={describedBy(id)}
              onChange={() => {
                setForm({ ...form, plan: value });
              }}
              className="mt-1 accent-accent"
            />
            <div>
              <label htmlFor={id}>{label}</label>
              <p id={describedBy(id)} className="text-ink-muted">
                {help}
                {value === "repository" && branch !== undefined
                  ? ` SpoolHQ makes one commit on ${branch}${pushed}.`
                  : null}
              </p>
            </div>
          </div>
        );
      })}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
