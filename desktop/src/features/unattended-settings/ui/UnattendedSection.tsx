import { CircleAlert, ShieldAlert } from "lucide-react";
import { useId, useState, type ReactNode } from "react";

import { ConfirmDialog, describedBy, Field, Input } from "@/shared/ui";

import {
  RESOLVER_RULE,
  RULES,
  UNVERIFIED_RULE,
  waiverSummary,
  type Budget,
  type Rule,
  type UnattendedForm,
} from "../model/unattended-form";

const OFF_REASON =
  "Turn on unattended mode first: these only apply to unattended runs";

const RESOLVER_OFF_REASON =
  "Turn on “Let an agent resolve blocked tickets” first: this only applies to tickets it changed";

const STOPS_NEW_WORK =
  "Checked before each attempt, so the attempt that crosses it still finishes: it stops new work, not spend. Empty means no ceiling.";

const BUDGET_TEXT: Record<Budget, { label: string; hint: string }> = {
  budget_tokens: {
    label: "Token ceiling",
    hint: `Weighted tokens for a whole unattended Run all, across resumes, not per ticket. ${STOPS_NEW_WORK}`,
  },
  budget_minutes: {
    label: "Minute ceiling",
    hint: `Working minutes for a whole unattended Run all (paused time doesn't count), not per ticket. ${STOPS_NEW_WORK}`,
  },
};

/**
 * A disabled control with its reason in a tooltip shown on hover and on keyboard focus
 * (on a focusable wrapper, since a disabled control gets neither), as ReasonButton.
 * Give the control `aria-describedby` with `id`. CSS only: the CSP blocks inline styles.
 */
function WithReason({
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

/** A checkbox with its help text; disabled, muted and explained while `reason` is set. */
function Setting({
  id,
  label,
  help,
  checked,
  reason,
  onChange,
}: {
  id: string;
  label: string;
  help: string;
  checked: boolean;
  reason: string | null;
  onChange: (checked: boolean) => void;
}) {
  return (
    <div className="flex flex-col gap-1">
      <WithReason id={`${id}-reason`} reason={reason}>
        <label
          className={
            reason
              ? "flex items-center gap-2 text-sm text-ink-muted"
              : "flex items-center gap-2 text-sm font-medium"
          }
        >
          <input
            type="checkbox"
            checked={checked}
            disabled={!!reason}
            aria-describedby={reason ? `${id}-reason` : id}
            onChange={(event) => {
              onChange(event.target.checked);
            }}
          />
          {label}
        </label>
      </WithReason>
      <p id={id} className="text-sm text-ink-muted">
        {help}
      </p>
    </div>
  );
}

function ErrorLine({ text }: { text: string | null }) {
  return text ? (
    <p role="alert" className="flex items-center gap-2 text-sm text-danger">
      <CircleAlert aria-hidden className="size-4 shrink-0" />
      {text}
    </p>
  ) : null;
}

/** V2 · Settings tab: `run.unattended`, the rules it may waive and its two budgets. */
export function UnattendedSection({
  form,
  errorFor,
  onChange,
}: {
  form: UnattendedForm;
  errorFor: (field: string) => string | null;
  onChange: (form: UnattendedForm) => void;
}) {
  const id = useId();
  const [asking, setAsking] = useState<Rule | null>(null);
  const reason = form.unattended ? null : OFF_REASON;
  const summary = waiverSummary(form.allow);
  const pending = RULES.find((rule) => rule.name === asking);
  const setAllow = (allow: Rule[]) => {
    onChange({ ...form, allow });
  };
  const waive = (name: Rule, on: boolean) => {
    if (on) {
      setAsking(name); // waived only once confirmed
    } else {
      setAllow(form.allow.filter((other) => other !== name));
    }
  };

  return (
    <section aria-labelledby={`${id}-heading`} className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <h2 id={`${id}-heading`} className="text-lg font-semibold">
          Unattended mode
        </h2>
        <p className="text-sm text-ink-muted">
          Lets Run all work through the plan with nobody watching. Saved to the
          run section of project.yaml.
        </p>
        {summary ? (
          <p className="flex items-center gap-2 text-sm font-medium text-warning">
            <ShieldAlert aria-hidden className="size-4 shrink-0" />
            {summary}
          </p>
        ) : null}
      </div>

      <div className="flex flex-col gap-1">
        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            type="checkbox"
            checked={form.unattended}
            aria-describedby={`${id}-toggle`}
            onChange={(event) => {
              onChange({ ...form, unattended: event.target.checked });
            }}
          />
          Merge without asking me, and keep going past blocked tickets
        </label>
        <p id={`${id}-toggle`} className="text-sm text-ink-muted">
          {form.unattended
            ? "On: Run all grants the approvals that exist only to ask a person (review required, large diffs) and carries on past a blocked ticket. The checks below still stop a ticket unless you waive them."
            : "Off: every approval waits for you, and Run all stops at the first ticket that needs you."}
        </p>
        <ErrorLine text={errorFor("run.unattended")} />
      </div>

      <Setting
        id={`${id}-resolve`}
        label="Let an agent resolve blocked tickets"
        help="Allows an agent to edit this project's acceptance criteria while you are away."
        checked={form.resolve_blocks}
        reason={reason}
        onChange={(resolve_blocks) => {
          onChange({ ...form, resolve_blocks });
        }}
      />
      <ErrorLine text={errorFor("run.resolve_blocks")} />
      <Setting
        id={`${id}-resolver-merge`}
        label={RESOLVER_RULE.label}
        help={RESOLVER_RULE.consequence}
        checked={form.allow.includes(RESOLVER_RULE.name)}
        reason={reason ?? (form.resolve_blocks ? null : RESOLVER_OFF_REASON)}
        onChange={(on) => {
          setAllow(
            on
              ? [...form.allow, RESOLVER_RULE.name]
              : form.allow.filter((name) => name !== RESOLVER_RULE.name),
          );
        }}
      />

      <fieldset className="flex flex-col gap-3 rounded-md border p-4">
        <legend className="px-1 text-sm font-semibold">
          Also waive these checks
        </legend>
        <p className="text-sm text-ink-muted">
          Off by default: each one lets an agent widen its own limits.
        </p>
        {RULES.filter((rule) => rule !== RESOLVER_RULE).map((rule) => {
          const checked = form.allow.includes(rule.name);
          if (rule === UNVERIFIED_RULE) {
            return (
              <Setting
                key={rule.name}
                id={`${id}-${rule.name}`}
                label={rule.label}
                help={rule.consequence}
                checked={checked}
                reason={reason}
                onChange={(on) => {
                  waive(rule.name, on);
                }}
              />
            );
          }
          return (
            <WithReason
              key={rule.name}
              id={`${id}-${rule.name}-reason`}
              reason={reason}
            >
              <label
                className={
                  reason
                    ? "flex items-center gap-2 text-sm text-ink-muted"
                    : "flex items-center gap-2 text-sm"
                }
              >
                <input
                  type="checkbox"
                  checked={checked}
                  disabled={!!reason}
                  aria-describedby={
                    reason ? `${id}-${rule.name}-reason` : undefined
                  }
                  onChange={(event) => {
                    waive(rule.name, event.target.checked);
                  }}
                />
                {rule.label}
              </label>
            </WithReason>
          );
        })}
        <ErrorLine text={errorFor("run.unattended_allow")} />
      </fieldset>

      {(["budget_tokens", "budget_minutes"] as const).map((key) => {
        const fieldId = `${id}-${key}`;
        const error = errorFor(`run.${key}`);
        return (
          <Field
            key={key}
            id={fieldId}
            label={BUDGET_TEXT[key].label}
            hint={BUDGET_TEXT[key].hint}
            error={error}
          >
            <WithReason id={`${fieldId}-reason`} reason={reason}>
              <Input
                id={fieldId}
                inputMode="numeric"
                value={form[key]}
                placeholder="No ceiling"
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

      <ConfirmDialog
        open={pending !== undefined}
        title={`Waive “${pending?.label ?? ""}”?`}
        consequence={pending?.consequence ?? ""}
        action="Waive this check"
        destructive
        onConfirm={() => {
          if (pending) {
            setAllow([...form.allow, pending.name]);
          }
          setAsking(null);
        }}
        onCancel={() => {
          setAsking(null);
        }}
      />
    </section>
  );
}
