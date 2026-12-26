import { useMutation, useQueryClient } from "@tanstack/react-query";

import {
  asTyped,
  createTicket,
  joinBody,
  saveTicket,
  splitBody,
  type TicketDetail,
  type TicketMeta,
} from "@/entities/ticket";
import { DaemonError, queryKeys } from "@/shared/api";

export interface Draft {
  title: string;
  scope: string;
  doneWhen: string;
  dependsOn: string[];
  estimate: string;
  reviewRequired: boolean;
  /** Ids of the UI spec's screens. */
  screens: string[];
  uiShell: boolean;
  /** Files and folders it reads and no ticket creates. */
  inputs: string[];
}

export type FieldName = keyof Draft | "allowDeletions" | "form";

/** The editable parts of a ticket, as the form shows them. */
export function draftOf(ticket: TicketDetail): Draft {
  const parts = splitBody(ticket.body);
  return {
    title: ticket.meta.title,
    scope: asTyped(parts.scope),
    doneWhen: asTyped(parts.doneWhen),
    dependsOn: [...(ticket.meta.depends_on ?? [])],
    estimate: String(ticket.meta.estimate_h),
    reviewRequired: ticket.meta.review_required,
    screens: [...(ticket.meta.screens ?? [])],
    uiShell: ticket.meta.ui_shell,
    inputs: [...(ticket.meta.inputs ?? [])],
  };
}

/** The Add ticket form before anything is typed; a planner draft fills it instead. */
export const EMPTY_DRAFT: Draft = {
  title: "",
  scope: "",
  doneWhen: "",
  dependsOn: [],
  estimate: "1",
  reviewRequired: false,
  screens: [],
  uiShell: false,
  inputs: [],
};

export const sameDraft = (a: Draft, b: Draft) =>
  JSON.stringify(a) === JSON.stringify(b);

/** Why the draft can't be saved yet, or null. */
export function checkDraft(draft: Draft): Problems {
  const errors: Problems = {};
  const hours = Number(draft.estimate);
  if (draft.title.trim() === "") {
    errors.title = "Give the ticket a title";
  }
  if (!(hours >= 0.5 && hours <= 8 && Number.isInteger(hours * 2))) {
    errors.estimate = "Between 0.5 and 8 h, in steps of 0.5";
  }
  if (draft.inputs.length > INPUTS_MAX) {
    errors.inputs = `At most ${String(INPUTS_MAX)} paths: name a folder instead`;
  } else if (draft.inputs.some((path) => inputProblem(path) !== null)) {
    errors.inputs = "Correct the paths marked in red";
  } else if (new Set(draft.inputs).size < draft.inputs.length) {
    errors.inputs = "A path is listed more than once";
  }
  return errors;
}

/** `ids` with `id` added or taken out. */
export const toggled = (ids: readonly string[], id: string, on: boolean) =>
  on ? [...ids, id] : ids.filter((other) => other !== id);

export type Problems = Partial<Record<FieldName, string>>;

/** The fields still wrong: the draft's own problems, then the form's checks. */
export const problemCount = (draft: Draft, drafted: Problems) =>
  Object.keys({ ...checkDraft(draft), ...drafted }).length;

/** Why `glob` may not go in `allow_deletions`, or null: the daemon's `glob_problem`
 * (`services/tickets/model.py`), mirrored so each entry shows its problem as it is
 * typed. The daemon still validates on save. */
export function globProblem(glob: string): string | null {
  const parts = glob.split("/");
  if (glob.trim() === "") {
    return "Type a glob like backend/tests/test_items*.py, or remove this entry";
  }
  if (!glob.includes("/")) {
    return `'${glob}' has no directory: name the folder, like backend/tests/${glob}`;
  }
  if (
    glob.startsWith("/") ||
    glob.includes("\\") ||
    parts.some((part) => part === "" || part === "." || part === "..")
  ) {
    return `'${glob}' must be a relative path with no empty, '.' or '..' parts`;
  }
  if (/[*?[]/.test(parts[0] ?? "")) {
    return `'${glob}' must start with a directory name, not a wildcard`;
  }
  return null;
}

const INPUTS_MAX = 30;

/** Why `path` may not go in `inputs`, or null: the daemon's `path_problem`, mirrored like
 * {@link globProblem}. A folder may end in one slash; the daemon takes it off. */
export function inputProblem(path: string): string | null {
  const parts = path.trim().replace(/\/$/, "").split("/");
  if (path.trim() === "") {
    return "Type a path like data/runs.csv, or remove this entry";
  }
  if (
    path.includes("\\") ||
    /^[A-Za-z]:/.test(path) ||
    parts.some((part) => part === "" || part === "." || part === "..")
  ) {
    return `'${path}' must be a relative path with no empty, '.' or '..' parts`;
  }
  if (/[*?]/.test(path)) {
    return `'${path}' has a wildcard, but paths are exact: name each file, or their folder`;
  }
  return null;
}

/** How many of `globs` have a problem. */
export const globProblemCount = (globs: readonly string[]) =>
  globs.filter((glob) => globProblem(glob) !== null).length;

export const fixFirst = (count: number) =>
  `Fix ${String(count)} problem${count === 1 ? "" : "s"} first`;

/** The daemon's field name (`meta.depends_on`, `done_when`) as the form's. */
export const FIELDS: Record<string, FieldName> = {
  "meta.title": "title",
  "meta.depends_on": "dependsOn",
  "meta.estimate_h": "estimate",
  "meta.review_required": "reviewRequired",
  "meta.screens": "screens",
  "meta.ui_shell": "uiShell",
  "meta.inputs": "inputs",
  "meta.allow_deletions": "allowDeletions",
  done_when: "doneWhen",
  body: "scope",
  // A new ticket's fields (`POST …/tickets`).
  title: "title",
  scope: "scope",
  depends_on: "dependsOn",
  estimate_h: "estimate",
  review_required: "reviewRequired",
  screens: "screens",
  ui_shell: "uiShell",
  inputs: "inputs",
  allow_deletions: "allowDeletions",
};

export type SaveError =
  | { kind: "conflict"; etag: string }
  | { kind: "field"; field: FieldName; message: string };

export function saveError(error: unknown): SaveError {
  if (error instanceof DaemonError && error.detail.kind === "api") {
    const { status, etag, field, message } = error.detail;
    if (status === 412 && etag) {
      return { kind: "conflict", etag };
    }
    return { kind: "field", field: FIELDS[field ?? ""] ?? "form", message };
  }
  return {
    kind: "field",
    field: "form",
    message: error instanceof Error ? error.message : String(error),
  };
}

/** Save the draft over the file whose ETag is `etag`, or as a new ticket when there
 * is none yet; refetch the tickets after. Resolves to the ticket's id. */
export function useSaveDraft(project: string, ticket: TicketDetail | null) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({
      draft,
      etag,
      allowDeletions,
    }: {
      draft: Draft;
      etag: string;
      /** The test files it may delete. */
      allowDeletions?: string[] | undefined;
    }) => {
      if (ticket === null) {
        return createTicket(project, {
          title: draft.title,
          scope: draft.scope,
          done_when: draft.doneWhen,
          depends_on: draft.dependsOn,
          estimate_h: Number(draft.estimate),
          review_required: draft.reviewRequired,
          ui_shell: draft.uiShell,
          ...(draft.screens.length > 0 && { screens: draft.screens }),
          ...(draft.inputs.length > 0 && { inputs: draft.inputs }),
          ...(allowDeletions?.length && { allow_deletions: allowDeletions }),
        });
      }
      const meta: TicketMeta = {
        ...ticket.meta,
        title: draft.title,
        depends_on: draft.dependsOn,
        estimate_h: Number(draft.estimate),
        review_required: draft.reviewRequired,
        screens: draft.screens,
        ui_shell: draft.uiShell,
        inputs: draft.inputs.map((path) => path.trim().replace(/\/$/, "")),
        ...(allowDeletions && { allow_deletions: allowDeletions }),
      };
      const body = joinBody(
        splitBody(ticket.body),
        draft.scope,
        draft.doneWhen,
      );
      await saveTicket(project, ticket.id, meta, body, etag);
      return ticket.id;
    },
    onSuccess: () =>
      Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.tickets(project) }),
        // A new ticket changes the project's count and what runs next.
        ticket === null
          ? queryClient.invalidateQueries({ queryKey: queryKeys.projects })
          : null,
      ]),
  });
}
