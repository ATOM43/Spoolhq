/**
 * The Unattended section's form and how it maps to `project.yaml`'s `run`: the
 * `unattended` switch, `resolve_blocks` (T95), the rules `unattended_allow` waives and the two budgets.
 * Only what the user changed is touched; an empty budget is no key (no ceiling).
 */

/** The rules `run.unattended_allow` accepts, as `UnattendedRule` in the daemon's
 * `run_settings.py` (a test reads that file, so the two can't drift). */
export const RULES = [
  {
    name: "protected_paths",
    label: "Merge changes to protected paths",
    consequence:
      "A change to a protected path, such as CI configuration, migrations or auth code, merges without anyone looking at it. An agent could change its own checks.",
  },
  {
    name: "new_dependencies",
    label: "Merge changes that add dependencies",
    consequence:
      "A ticket that adds a package to a manifest or lockfile merges without anyone checking the package.",
  },
  {
    name: "needs_human",
    label: "Merge when the review can't be read",
    consequence:
      "When the reviewer agent's answer can't be read twice in a row, the change merges on the gates alone, with no review.",
  },
  {
    name: "unanchored_criteria",
    label: "Merge tickets whose criteria no gate checks",
    consequence:
      "A ticket whose “Done when” criteria no gate checks beyond smoke merges without anyone confirming them.",
  },
  {
    name: "resolver_touched",
    label: "Merge tickets the resolver changed without asking",
    consequence:
      "The gates and the reviewer still have to pass. You can see every change afterwards.",
  },
  {
    name: "unverified_items",
    label: "Merge when some items couldn't be verified",
    consequence:
      'If every gate passes and nothing is marked "not met", the ticket merges and is marked as having unverified items. A real gap in those items can slip through.',
  },
] as const;
export type Rule = (typeof RULES)[number]["name"];
/** Shown beside the resolver's own setting, not among the other waivers. */
export const RESOLVER_RULE = RULES[4];
/** Its consequence is also shown as help text, not only when confirming. */
export const UNVERIFIED_RULE = RULES[5];
export const BUDGETS = ["budget_tokens", "budget_minutes"] as const;
export type Budget = (typeof BUDGETS)[number];

/** The 422 fields the section shows next to its controls. */
export const UNATTENDED_FIELDS = [
  "run.unattended",
  "run.resolve_blocks",
  "run.unattended_allow",
  "run.budget_tokens",
  "run.budget_minutes",
];

export interface UnattendedForm {
  unattended: boolean;
  resolve_blocks: boolean;
  allow: Rule[];
  budget_tokens: string; // "" = no ceiling
  budget_minutes: string;
}

type Data = Record<string, unknown>;

function record(value: unknown): Data {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Data)
    : {};
}

const isRule = (value: unknown): value is Rule =>
  RULES.some((rule) => rule.name === value);

/** `list`'s rules in `RULES` order, so a reordered file is not an edit. */
const ordered = (list: readonly unknown[]): Rule[] =>
  RULES.map((rule) => rule.name).filter((name) => list.includes(name));

export function unattendedFrom(settings: Data): UnattendedForm {
  const run = record(settings.run);
  const allow = Array.isArray(run.unattended_allow) ? run.unattended_allow : [];
  const budget = (value: unknown) =>
    typeof value === "number" ? String(value) : "";
  return {
    unattended: run.unattended === true,
    resolve_blocks: run.resolve_blocks === true,
    allow: allow.filter(isRule),
    budget_tokens: budget(run.budget_tokens),
    budget_minutes: budget(run.budget_minutes),
  };
}

/** A budget as sent: a whole number, or the text as typed so the daemon's 422 names it. */
function budgetValue(text: string): unknown {
  const trimmed = text.trim();
  if (!trimmed) {
    return undefined;
  }
  return /^\d+$/.test(trimmed) ? Number(trimmed) : trimmed;
}

/** `base` with the form's `run` keys applied; the other keys keep their values. */
export function withUnattended(base: Data, form: UnattendedForm): Data {
  const before = record(base.run);
  const same = unattendedFrom(base);
  const run: Data = { ...before };
  if (form.unattended !== same.unattended) {
    run.unattended = form.unattended;
  }
  if (form.resolve_blocks !== same.resolve_blocks) {
    run.resolve_blocks = form.resolve_blocks;
  }
  if (ordered(form.allow).join() !== ordered(same.allow).join()) {
    run.unattended_allow = ordered(form.allow);
  }
  const emptied: string[] = [];
  for (const key of BUDGETS) {
    if (form[key].trim() !== same[key]) {
      const value = budgetValue(form[key]);
      if (value === undefined) {
        emptied.push(key);
      } else {
        run[key] = value;
      }
    }
  }
  const kept = Object.fromEntries(
    Object.entries(run).filter(([key]) => !emptied.includes(key)),
  );
  if (JSON.stringify(kept) === JSON.stringify(before)) {
    return base;
  }
  return { ...base, run: kept };
}

/** "2 waived: Merge changes to protected paths, Merge …", or null when none is. */
export function waiverSummary(allow: readonly Rule[]): string | null {
  const labels = RULES.filter((rule) => allow.includes(rule.name)).map(
    (rule) => rule.label,
  );
  return labels.length > 0
    ? `${String(labels.length)} waived: ${labels.join("; ")}`
    : null;
}
