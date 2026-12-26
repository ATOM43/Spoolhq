import { LIMIT_KEYS, limitOf, LIMITS, type LimitKey } from "@/entities/run";

/** The Limits section's form: each limit as typed, and the ticket's token budget
 * (`agents.budget_per_ticket.tokens`), empty for none. */
export type LimitsForm = Record<LimitKey, string> & { budget_tokens: string };

type Data = Record<string, unknown>;

/** The 422 fields the section shows next to its inputs. */
export const BUDGET_FIELD = "agents.budget_per_ticket.tokens";
export const LIMIT_FIELDS = [
  ...LIMIT_KEYS.map((key) => `limits.${key}`),
  BUDGET_FIELD,
];

const record = (value: unknown) => (value ?? {}) as Data;
const budgetOf = (settings: Data) =>
  record(record(settings.agents).budget_per_ticket);

const formOf = (
  value: (key: LimitKey) => number,
  tokens: unknown = null,
): LimitsForm => ({
  gate_retries: String(value("gate_retries")),
  review_retries: String(value("review_retries")),
  max_reviews: String(value("max_reviews")),
  max_resolutions: String(value("max_resolutions")),
  budget_tokens: typeof tokens === "number" ? String(tokens) : "",
});

export const limitsFrom = (settings: Data): LimitsForm =>
  formOf((key) => limitOf(settings, key), budgetOf(settings).tokens);

export const DEFAULT_LIMITS = formOf((key) => LIMITS[key].fallback);

/** The number typed, or null when it isn't a whole one. */
function whole(text: string): number | null {
  const trimmed = text.trim();
  return /^\d+$/.test(trimmed) ? Number(trimmed) : null;
}

/** The range, when what is typed isn't in it. */
export function rangeError(form: LimitsForm, key: LimitKey): string | null {
  const { min, max } = LIMITS[key];
  const value = whole(form[key]);
  return value === null || value < min || value > max
    ? `Must be a whole number from ${String(min)} to ${String(max)}`
    : null;
}

/** Why the typed budget can't be one; empty is no budget. */
export function budgetError({
  budget_tokens: text,
}: LimitsForm): string | null {
  return text.trim() === "" || (whole(text) ?? 0) > 0
    ? null
    : "Must be a whole number above 0, or empty for no budget";
}

/** `data` without `key`. */
const without = (data: Data, key: string): Data =>
  Object.fromEntries(Object.entries(data).filter(([name]) => name !== key));

/** `base` with the token budget typed; a budget in dollars stays. */
function withBudget(base: Data, text: string): Data {
  const rest = without(budgetOf(base), "tokens");
  const budget = text === "" ? rest : { ...rest, tokens: whole(text) ?? text };
  const agents = without(record(base.agents), "budget_per_ticket");
  return {
    ...base,
    agents:
      Object.keys(budget).length > 0
        ? { ...agents, budget_per_ticket: budget }
        : agents,
  };
}

/** `base` with the limits that changed; the other keys keep their values. Text that isn't
 * a number goes as typed, for the daemon to refuse. */
export function withLimits(base: Data, form: LimitsForm): Data {
  const before = limitsFrom(base);
  const changed = LIMIT_KEYS.filter((key) => form[key].trim() !== before[key]);
  const tokens = form.budget_tokens.trim();
  if (tokens !== before.budget_tokens) {
    base = withBudget(base, tokens);
  }
  if (changed.length === 0) {
    return base;
  }
  const limits: Data = { ...(base.limits as Data | null | undefined) };
  for (const key of changed) {
    limits[key] = whole(form[key]) ?? form[key].trim();
  }
  return { ...base, limits };
}

/** "3 retries after failed checks · 2 after a review · 4 reviews · 2 resolver actions",
 * and the token budget if there is one. */
export function limitsSummary(form: LimitsForm): string {
  const count = (key: LimitKey, one: string, many: string) => {
    const text = form[key].trim() || "?";
    return `${text} ${text === "1" ? one : many}`;
  };
  return [
    `${count("gate_retries", "retry", "retries")} after failed checks`,
    `${form.review_retries.trim() || "?"} after a review`,
    count("max_reviews", "review", "reviews"),
    count("max_resolutions", "resolver action", "resolver actions"),
    ...(form.budget_tokens.trim()
      ? [`${form.budget_tokens.trim()} tokens`]
      : []),
  ].join(" · ");
}
