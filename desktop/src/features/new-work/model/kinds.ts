import type { BriefKind } from "@/entities/feature";

/** A part of the text, as the dialog asks for it. */
interface Part {
  key: "text" | "happened" | "expected" | "steps";
  label: string;
  hint?: string;
  rows: number;
  /** What is said while it is blank; null where it may be. */
  missing: string | null;
}

interface Kind {
  name: string;
  about: string;
  /** The button that saves and plans it. */
  plan: string;
  /** The button of an approved one, which can't be changed. */
  again: string;
  parts: readonly Part[];
  /** Under the parts. */
  help?: string;
}

/** The kinds of new work, in the order of the choice. */
export const KINDS: Record<BriefKind, Kind> = {
  feature: {
    name: "Feature",
    about:
      "Something new that the project should do. It gets tickets of its own.",
    plan: "Plan feature",
    again: "Describe a change as a new feature",
    parts: [
      {
        key: "text",
        label: "What it should do",
        hint: "What it should do, for whom, and what must not change. Markdown.",
        rows: 8,
        missing: "Say what it should do first",
      },
    ],
  },
  bug: {
    name: "Bug",
    about:
      "Something that doesn't work as it should. It gets a ticket that fixes it.",
    plan: "Plan fix",
    again: "Report it again as a new bug",
    parts: [
      {
        key: "happened",
        label: "What happened",
        rows: 3,
        missing: "Say what happened first",
      },
      {
        key: "expected",
        label: "What should have happened",
        rows: 3,
        missing: "Say what should have happened first",
      },
      {
        key: "steps",
        label: "How to get there (optional)",
        rows: 3,
        missing: null,
      },
    ],
    help: "One bug per report.",
  },
};
