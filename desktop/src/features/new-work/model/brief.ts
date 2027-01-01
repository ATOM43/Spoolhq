/** The daemon's limits for a brief (`services/tickets/briefs.py`), in characters. */
export const TITLE_MAX = 80;
export const TEXT_MAX = 20_000;
/** From here on the dialog counts. */
const NEARLY = 0.9;

export interface BriefInput {
  title: string;
  text: string;
}

/** As Python counts: an emoji is one. */
const length = (text: string) => Array.from(text).length;

export function briefErrors({ title, text }: BriefInput) {
  const over = (value: string, max: number) =>
    length(value) > max
      ? `At most ${max.toLocaleString("en-US")} characters`
      : null;
  return { title: over(title.trim(), TITLE_MAX), text: over(text, TEXT_MAX) };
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
  if (input.text.trim() === "") {
    return "Say what it should do first";
  }
  return errors.title || errors.text
    ? "Shorten the text marked in red first"
    : null;
}
