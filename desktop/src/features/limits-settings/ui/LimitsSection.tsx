import { ChevronRight } from "lucide-react";
import { useId, useState } from "react";

import { LIMIT_KEYS, useCurrentRun, type LimitKey } from "@/entities/run";
import { Button, describedBy, Field, Input, WithReason } from "@/shared/ui";

import {
  BUDGET_FIELD,
  budgetError,
  DEFAULT_LIMITS,
  limitsSummary,
  rangeError,
  type LimitsForm,
} from "../model/limits-form";

const RESOLVER_OFF_REASON =
  "Turn on “Let an agent resolve blocked tickets” first: without it no resolver acts";

const TEXT: Record<LimitKey, { label: string; hint: string }> = {
  gate_retries: {
    label: "Retries after failed checks",
    hint: "How often the agent may try again when lint, tests or another check fails",
  },
  review_retries: {
    label: "Retries after a review",
    hint: "A round that solved everything asked before is free",
  },
  max_reviews: {
    label: "Most reviews per ticket",
    hint: "Ends a ticket whose reviews keep finding something new; never fewer than the retries after a review allow",
  },
  max_resolutions: {
    label: "Resolver actions per ticket",
    hint: "How often the resolver may change a blocked ticket or send its work back",
  },
};

/** V2 · Settings tab: how often a ticket is tried before it needs a person. Closed by
 * default, its line showing the numbers; an error opens it. */
export function LimitsSection({
  project,
  form,
  resolver,
  errorFor,
  onChange,
}: {
  project: string;
  form: LimitsForm;
  /** Whether the resolver is on in the form above. */
  resolver: boolean;
  errorFor: (field: string) => string | null;
  onChange: (form: LimitsForm) => void;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const active = useCurrentRun(project).data?.active === true;
  const budgetProblem = budgetError(form) ?? errorFor(BUDGET_FIELD);
  const errors = LIMIT_KEYS.map(
    (key) => rangeError(form, key) ?? errorFor(`limits.${key}`),
  );

  return (
    <details
      open={open || errors.some(Boolean) || budgetProblem !== null}
      onToggle={(event) => {
        setOpen(event.currentTarget.open);
      }}
      className="group border-t pt-3"
    >
      <summary className="flex cursor-pointer list-none items-center gap-2 rounded-md outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50 [&::-webkit-details-marker]:hidden">
        <ChevronRight
          aria-hidden
          className="size-4 shrink-0 transition-transform group-open:rotate-90"
        />
        <h2 className="text-lg font-semibold">Limits</h2>
        <span className="truncate text-sm text-ink-muted">
          {limitsSummary(form)}
        </span>
      </summary>
      <div className="flex flex-col gap-5 pt-4">
        <p className="text-sm text-ink-muted">
          How often a ticket is tried before it needs you. Saved to
          project.yaml.
          {active
            ? " A run in progress uses this from its next start or resume."
            : null}
        </p>
        {LIMIT_KEYS.map((key, index) => {
          const fieldId = `${id}-${key}`;
          const error = errors[index] ?? null;
          const reason =
            key === "max_resolutions" && !resolver ? RESOLVER_OFF_REASON : null;
          return (
            <Field
              key={key}
              id={fieldId}
              label={TEXT[key].label}
              hint={TEXT[key].hint}
              error={error}
            >
              <WithReason id={`${fieldId}-reason`} reason={reason}>
                <Input
                  id={fieldId}
                  inputMode="numeric"
                  value={form[key]}
                  disabled={!!reason}
                  aria-invalid={!!error}
                  aria-describedby={[
                    describedBy(fieldId),
                    reason ? `${fieldId}-reason` : "",
                  ]
                    .join(" ")
                    .trim()}
                  onChange={(event) => {
                    onChange({ ...form, [key]: event.target.value });
                  }}
                />
              </WithReason>
            </Field>
          );
        })}
        <Field
          id={`${id}-budget`}
          label="Token budget per ticket"
          hint="Empty: no budget. Checked before each attempt with every backend, subscriptions included; tokens read from the cache count a tenth"
          error={budgetProblem}
        >
          <Input
            id={`${id}-budget`}
            inputMode="numeric"
            placeholder="No budget"
            value={form.budget_tokens}
            aria-invalid={budgetProblem !== null}
            aria-describedby={describedBy(`${id}-budget`)}
            onChange={(event) => {
              onChange({ ...form, budget_tokens: event.target.value });
            }}
          />
        </Field>
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          onClick={() => {
            onChange(DEFAULT_LIMITS);
          }}
        >
          Reset to defaults
        </Button>
      </div>
    </details>
  );
}
