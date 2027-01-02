import { TriangleAlert } from "lucide-react";
import { useEffect, useId, useState, type ReactNode } from "react";

import type { Ticket, TicketDetail } from "@/entities/ticket";
import {
  Button,
  ConfirmDialog,
  describedBy,
  Field,
  Input,
  ReasonButton,
  Textarea,
} from "@/shared/ui";

import {
  checkDraft,
  draftOf,
  EMPTY_DRAFT,
  fixFirst,
  globProblemCount,
  inputProblem,
  sameDraft,
  saveError,
  toggled,
  useSaveDraft,
  type Draft,
  type FieldName,
  type SaveError,
} from "../model/form";
import { CheckId, CheckList } from "./CheckList";
import { DeletionGlobs } from "./DeletionGlobs";
import { PathRows } from "./PathRows";
import { ScreensField } from "./ScreensField";

/**
 * The drawer in edit mode: title, Scope and "Done when" as markdown, dependencies,
 * estimate and review required, with Save and Cancel at the bottom. Saves with the
 * file's ETag; a 412 shows "Changed on disk · Reload · Keep mine", a 422 its field.
 * With `ticket` null it is the Add ticket form: Save creates the ticket, and `draft`
 * fills it in first, still unsaved.
 */
export function TicketEditForm({
  project,
  ticket,
  etag = "",
  draft: filled,
  others,
  onDone,
  onReload,
  onDirtyChange,
}: {
  project: string;
  /** Null: a new ticket, not saved yet. */
  ticket: TicketDetail | null;
  /** The ETag of the file `ticket` was read from. */
  etag?: string;
  /** What a new ticket's form starts with; default: empty. */
  draft?: Draft | undefined;
  /** The project's other tickets, for the dependency picker. */
  others: readonly Ticket[];
  /** Leave edit mode: saved (with the ticket's id), or cancelled. */
  onDone: (saved?: string) => void;
  /** Read the ticket from disk again (this form is then remounted). */
  onReload?: () => void;
  onDirtyChange: (dirty: boolean) => void;
}) {
  const id = useId();
  const [initial] = useState(() =>
    ticket ? draftOf(ticket) : (filled ?? EMPTY_DRAFT),
  );
  const [draft, setDraft] = useState(initial);
  const name = ticket ? `Edit ${ticket.id}` : "New ticket";
  const [error, setError] = useState<SaveError | null>(null);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const save = useSaveDraft(project, ticket);
  const [before] = useState(() => ticket?.meta.allow_deletions ?? []);
  const [allowDeletions, setAllowDeletions] = useState(before);
  // A pre-filled new ticket is unsaved text too: it can be saved, and leaving asks.
  const dirty =
    !sameDraft(draft, ticket ? initial : EMPTY_DRAFT) ||
    JSON.stringify(allowDeletions) !== JSON.stringify(before);
  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);

  // An untouched new form isn't shown its errors yet.
  const problems = ticket || dirty ? checkDraft(draft) : {};
  const fieldError = (name: FieldName) =>
    problems[name] ??
    (error?.kind === "field" && error.field === name ? error.message : null);
  const set = <K extends keyof Draft>(key: K, value: Draft[K]) => {
    setDraft({ ...draft, [key]: value });
    if (error?.kind === "field" && error.field === key) {
      setError(null);
    }
  };
  const submit = (over: string) => {
    save.mutate(
      { draft, etag: over, allowDeletions },
      {
        onSuccess: (id) => {
          setError(null);
          onDirtyChange(false);
          onDone(id);
        },
        onError: (failure) => {
          setError(saveError(failure));
        },
      },
    );
  };
  const left = globProblemCount(allowDeletions);
  const reason = save.isPending
    ? "Waiting for the daemon to answer"
    : left > 0
      ? fixFirst(left)
      : Object.keys(problems).length > 0
        ? "Fix the fields marked in red first"
        : !dirty
          ? ticket
            ? "Nothing changed yet"
            : "Give the ticket a title first"
          : error?.kind === "conflict"
            ? "Reload or keep yours first"
            : null;

  // Existing tickets, and any dependency that isn't one so it can still be unticked.
  const known = others.map((other) => ({
    id: other.id,
    title: other.meta.title,
  }));
  const choices = [
    ...known,
    ...draft.dependsOn
      .filter((dep) => !known.some((choice) => choice.id === dep))
      .map((dep) => ({ id: dep, title: "Not found" })),
  ];

  return (
    <>
      <form
        aria-label={name}
        className="flex flex-col gap-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (reason === null) {
            submit(etag);
          }
        }}
      >
        {error?.kind === "conflict" ? (
          <div
            role="alert"
            className="flex flex-wrap items-center gap-2 rounded-md border border-warning bg-surface-sunken px-3 py-2 text-sm"
          >
            <TriangleAlert aria-hidden className="size-4 text-warning" />
            <span>Changed on disk</span>·
            <Button
              type="button"
              variant="link"
              size="sm"
              className="px-0"
              onClick={onReload}
            >
              Reload
            </Button>
            ·
            <Button
              type="button"
              variant="link"
              size="sm"
              className="px-0"
              onClick={() => {
                submit(error.etag);
              }}
            >
              Keep mine
            </Button>
          </div>
        ) : null}
        <Field id={`${id}-title`} label="Title" error={fieldError("title")}>
          <Input
            id={`${id}-title`}
            value={draft.title}
            aria-invalid={!!fieldError("title")}
            aria-describedby={describedBy(`${id}-title`)}
            onChange={(event) => {
              set("title", event.target.value);
            }}
          />
        </Field>
        <Markdown
          id={`${id}-scope`}
          label="Scope"
          value={draft.scope}
          error={fieldError("scope")}
          onChange={(value) => {
            set("scope", value);
          }}
        />
        <Markdown
          id={`${id}-done`}
          label="Done when"
          hint="One “- [ ] …” line per item the reviewer checks."
          value={draft.doneWhen}
          error={fieldError("doneWhen")}
          onChange={(value) => {
            set("doneWhen", value);
          }}
        />
        <PathRows
          legend="Files it reads"
          hint="Files and folders of the repository, such as data/runs.csv, that no ticket creates. The ticket starts only when they are committed."
          noun="file"
          paths={draft.inputs}
          problemOf={inputProblem}
          onChange={(inputs) => {
            set("inputs", inputs);
          }}
        />
        <FieldError id={`${id}-inputs`}>{fieldError("inputs")}</FieldError>
        <fieldset
          className="flex flex-col gap-1.5"
          aria-describedby={describedBy(`${id}-deps`)}
        >
          <legend className="mb-1.5 text-sm font-medium">Depends on</legend>
          {choices.length === 0 ? (
            <p className="text-sm text-ink-muted">No other tickets.</p>
          ) : (
            <CheckList
              rows={choices.map((other) => ({
                key: other.id,
                label: <CheckId>{other.id}</CheckId>,
                detail: other.title,
                checked: draft.dependsOn.includes(other.id),
                onChange: (on) => {
                  set("dependsOn", toggled(draft.dependsOn, other.id, on));
                },
              }))}
            />
          )}
          <FieldError id={`${id}-deps`}>{fieldError("dependsOn")}</FieldError>
        </fieldset>
        <ScreensField
          project={project}
          screens={draft.screens}
          uiShell={draft.uiShell}
          error={fieldError("screens") ?? fieldError("uiShell")}
          onScreensChange={(screens) => {
            set("screens", screens);
          }}
          onUiShellChange={(uiShell) => {
            set("uiShell", uiShell);
          }}
        />
        <div className="flex flex-wrap items-start gap-6">
          <Field
            id={`${id}-estimate`}
            label="Estimate (h)"
            error={fieldError("estimate")}
          >
            <Input
              id={`${id}-estimate`}
              type="number"
              min={0.5}
              max={40}
              step={0.5}
              className="w-28"
              value={draft.estimate}
              aria-invalid={!!fieldError("estimate")}
              aria-describedby={describedBy(`${id}-estimate`)}
              onChange={(event) => {
                set("estimate", event.target.value);
              }}
            />
          </Field>
          <label className="flex items-center gap-2 pt-7 text-sm">
            <input
              type="checkbox"
              checked={draft.reviewRequired}
              onChange={(event) => {
                set("reviewRequired", event.target.checked);
              }}
            />
            Review required
          </label>
        </div>
        {ticket ? (
          <DeletionGlobs
            globs={allowDeletions}
            onChange={(globs) => {
              setAllowDeletions(globs);
              if (error?.kind === "field" && error.field === "allowDeletions") {
                setError(null);
              }
            }}
          />
        ) : null}
        <FieldError id={`${id}-deletions`}>
          {fieldError("allowDeletions")}
        </FieldError>
        <FieldError id={`${id}-form`}>{fieldError("form")}</FieldError>
        <div className="sticky bottom-0 flex justify-end gap-2 border-t bg-surface py-3">
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              if (dirty) {
                setConfirmCancel(true);
              } else {
                onDone();
              }
            }}
          >
            Cancel
          </Button>
          <ReasonButton type="submit" reason={reason}>
            Save
          </ReasonButton>
        </div>
      </form>
      <ConfirmDialog
        open={confirmCancel}
        title={ticket ? "Discard your changes?" : "Discard the new ticket?"}
        consequence={
          ticket
            ? `Your edits to ${ticket.id} aren't saved and will be lost.`
            : "The new ticket isn't saved and will be lost."
        }
        action="Discard changes"
        destructive
        onCancel={() => {
          setConfirmCancel(false);
        }}
        onConfirm={() => {
          setConfirmCancel(false);
          onDirtyChange(false);
          onDone();
        }}
      />
    </>
  );
}

function Markdown({
  id,
  label,
  hint,
  value,
  error,
  onChange,
}: {
  id: string;
  label: string;
  hint?: string;
  value: string;
  error: string | null;
  onChange: (value: string) => void;
}) {
  return (
    <Field id={id} label={label} hint={hint} error={error}>
      <Textarea
        id={id}
        rows={6}
        className="font-mono"
        value={value}
        aria-invalid={!!error}
        aria-describedby={describedBy(id)}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      />
    </Field>
  );
}

function FieldError({ id, children }: { id: string; children: ReactNode }) {
  return children ? (
    <p id={describedBy(id)} role="alert" className="text-sm text-danger">
      {children}
    </p>
  ) : null;
}
