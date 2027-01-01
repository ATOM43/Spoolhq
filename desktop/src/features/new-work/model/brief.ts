import type { BriefKind, FeatureDetail } from "@/entities/feature";
import type { Schemas } from "@/shared/api";

import { KINDS } from "./kinds";

/** The daemon's limits for a brief (`services/tickets/briefs.py`), in characters. */
export const TITLE_MAX = 80;
export const TEXT_MAX = 20_000;
/** From here on the dialog counts. */
const NEARLY = 0.9;

/** What is typed, for both kinds: changing the kind loses nothing. */
export interface BriefInput {
  kind: BriefKind;
  title: string;
  text: string;
  happened: string;
  expected: string;
  steps: string;
}

export const emptyBrief = (kind: BriefKind): BriefInput => ({
  kind,
  title: "",
  text: "",
  happened: "",
  expected: "",
  steps: "",
});

export const inputOf = (feature: FeatureDetail): BriefInput => ({
  kind: feature.kind,
  title: feature.title ?? "",
  text: feature.kind === "feature" ? (feature.text ?? "") : "",
  happened: feature.happened ?? "",
  expected: feature.expected ?? "",
  steps: feature.steps ?? "",
});

/** What the daemon takes for it: only what belongs to its kind. */
export const bodyOf = ({
  kind,
  title,
  text,
  ...report
}: BriefInput): Schemas["FeatureInput"] =>
  kind === "bug" ? { kind, title, ...report } : { kind, title, text };

/** Whether the daemon would store both as the same, without the blanks around them. */
export function sameBrief(a: BriefInput, b: BriefInput): boolean {
  const stored = (input: BriefInput) =>
    JSON.stringify(
      Object.entries(bodyOf(input)).map(([key, value]) =>
        key === "title"
          ? String(value).trim()
          : String(value).replace(/^\n+|\n+$/g, ""),
      ),
    );
  return a.kind === b.kind && stored(a) === stored(b);
}

/** As Python counts: an emoji is one. */
const length = (text: string) => Array.from(text).length;

/** The text of its kind: for a bug all parts, since the limit is for them together. */
export const wholeText = (input: BriefInput): string =>
  KINDS[input.kind].parts.map(({ key }) => input[key]).join("");

export function briefErrors(input: BriefInput) {
  const over = (value: string, max: number) =>
    length(value) > max
      ? `At most ${max.toLocaleString("en-US")} characters`
      : null;
  return {
    title: over(input.title.trim(), TITLE_MAX),
    text: over(wholeText(input), TEXT_MAX),
  };
}

/** "18,400 of 20,000 characters", once it gets close. */
export function counter(text: string, max: number): string | null {
  const count = length(text);
  return count >= max * NEARLY
    ? `${count.toLocaleString("en-US")} of ${max.toLocaleString("en-US")} characters`
    : null;
}

/** Why the brief can't be saved yet, or null. */
export function briefBlocker(input: BriefInput): string | null {
  const errors = briefErrors(input);
  if (input.title.trim() === "") {
    return "Give it a title first";
  }
  for (const { key, missing } of KINDS[input.kind].parts) {
    if (missing !== null && input[key].trim() === "") {
      return missing;
    }
  }
  return errors.title || errors.text
    ? "Shorten the text marked in red first"
    : null;
}
