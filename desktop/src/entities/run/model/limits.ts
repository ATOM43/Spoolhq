/** The keys of `limits` in project.yaml the app shows, with the daemon's defaults and
 * ranges (`Limits` in `services/projects/model.py`; a test reads that file, so the two
 * can't drift). */
export const LIMITS = {
  gate_retries: { fallback: 3, min: 0, max: 10 },
  review_retries: { fallback: 2, min: 0, max: 10 },
  max_reviews: { fallback: 6, min: 1, max: 20 },
  max_resolutions: { fallback: 3, min: 0, max: 10 },
} as const;
export type LimitKey = keyof typeof LIMITS;
export const LIMIT_KEYS = Object.keys(LIMITS) as LimitKey[];

/** The limit in a project.yaml as loaded; its default when the file has none. */
export function limitOf(
  settings: Record<string, unknown>,
  key: LimitKey,
): number {
  const limits = settings.limits as Record<string, unknown> | null | undefined;
  const value = limits?.[key];
  return typeof value === "number" ? value : LIMITS[key].fallback;
}

export interface RunLimits {
  gateRetries: number;
  reviewRetries: number;
  /** The most attempts until a person or the resolver acts: one per review and one per
   * retry after gates. */
  maxAttempts: number;
}

/** As `max_attempts` in the daemon's `runloop/retries.py`: a review that solved everything
 * asked before is free, so the reviews are bounded by `max_reviews` (never fewer than the
 * retries allow), and without review retries the first rejection ends it. */
export function runLimits(settings: Record<string, unknown>): RunLimits {
  const gateRetries = limitOf(settings, "gate_retries");
  const reviewRetries = limitOf(settings, "review_retries");
  const reviews =
    reviewRetries === 0
      ? 1
      : Math.max(limitOf(settings, "max_reviews"), 1 + reviewRetries);
  return { gateRetries, reviewRetries, maxAttempts: reviews + gateRetries };
}
