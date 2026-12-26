import { LIMIT_KEYS, limitOf, LIMITS, type LimitKey } from "@/entities/run";

/** The Limits section's form: each limit as typed. */
export type LimitsForm = Record<LimitKey, string>;

type Data = Record<string, unknown>;

/** The 422 fields the section shows next to its inputs. */
export const LIMIT_FIELDS = LIMIT_KEYS.map((key) => `limits.${key}`);

const formOf = (value: (key: LimitKey) => number): LimitsForm => ({
  gate_retries: String(value("gate_retries")),
  review_retries: String(value("review_retries")),
  max_reviews: String(value("max_reviews")),
  max_resolutions: String(value("max_resolutions")),
});

export const limitsFrom = (settings: Data): LimitsForm =>
  formOf((key) => limitOf(settings, key));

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

/** `base` with the limits that changed; the other keys keep their values. Text that isn't
 * a number goes as typed, for the daemon to refuse. */
export function withLimits(base: Data, form: LimitsForm): Data {
  const before = limitsFrom(base);
  const changed = LIMIT_KEYS.filter((key) => form[key].trim() !== before[key]);
  if (changed.length === 0) {
    return base;
  }
  const limits: Data = { ...(base.limits as Data | null | undefined) };
  for (const key of changed) {
    limits[key] = whole(form[key]) ?? form[key].trim();
  }
  return { ...base, limits };
}

/** "3 retries after failed checks · 2 after a review · 6 reviews · 3 resolver actions" */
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
  ].join(" · ");
}
