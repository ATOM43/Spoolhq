import {
  CircleAlert,
  CircleCheck,
  CircleX,
  LoaderCircle,
  Lock,
  PencilLine,
  TriangleAlert,
} from "lucide-react";
import {
  useId,
  useImperativeHandle,
  useRef,
  useState,
  type ReactNode,
  type Ref,
} from "react";
import { flushSync } from "react-dom";

import { Button, Markdown } from "@/shared/ui";

import type { Draft, SaveState } from "../model/autosave";
import { wordCount } from "../model/words";

type View = "split" | "source" | "preview";
const VIEWS: Record<View, string> = {
  split: "Split",
  source: "Source",
  preview: "Preview",
};

const SAVE_LOOK: Record<SaveState, { icon: ReactNode; label: string }> = {
  saved: { icon: <CircleCheck className="text-success" />, label: "Saved" },
  saving: {
    icon: <LoaderCircle className="animate-spin text-accent" />,
    label: "Saving…",
  },
  unsaved: {
    icon: <PencilLine className="text-ink-muted" />,
    label: "Unsaved changes",
  },
  conflict: {
    icon: <TriangleAlert className="text-warning" />,
    label: "Conflict",
  },
  error: { icon: <CircleX className="text-danger" />, label: "Error" },
};

export interface TextEditorHandle {
  /** Put the cursor into the source, which is shown for it. */
  write: () => void;
  /** To the conflict's choice, if there is one. */
  focusConflict: () => void;
}

/** A Markdown file with its save state, conflict bar, source and preview. */
export function TextEditor({
  file,
  draft,
  readOnly = null,
  placeholder,
  htmlAsText = false,
  actions,
  notices,
  ref,
}: {
  file: string;
  draft: Draft;
  /** Why the text can't be edited. */
  readOnly?: string | null;
  placeholder?: string | undefined;
  /** Shows raw HTML in the preview as text instead of dropping it. */
  htmlAsText?: boolean;
  /** At the end of the toolbar. */
  actions?: ReactNode;
  /** Under the toolbar, after the conflict and the save error. */
  notices?: ReactNode;
  ref?: Ref<TextEditorHandle>;
}) {
  const [view, setView] = useState<View>("split");
  const source = useRef<HTMLTextAreaElement>(null);
  const conflict = useRef<HTMLDivElement>(null);
  const whyReadOnly = useId();
  useImperativeHandle(ref, () => ({
    write: () => {
      flushSync(() => {
        setView((now) => (now === "preview" ? "split" : now));
      });
      source.current?.focus();
    },
    focusConflict: () => {
      conflict.current?.focus();
    },
  }));
  const look = SAVE_LOOK[draft.state];
  return (
    <>
      <div className="flex flex-wrap items-center gap-3 border-b px-6 py-2">
        <code className="font-mono text-sm">{file}</code>
        <span className="flex items-center gap-1.5 text-sm [&_svg]:size-4">
          {readOnly !== null && draft.state === "saved" ? (
            <>
              <Lock aria-hidden className="text-ink-muted" />
              Read-only
            </>
          ) : (
            <>
              <span aria-hidden>{look.icon}</span>
              {look.label}
            </>
          )}
        </span>
        {readOnly !== null ? (
          <span id={whyReadOnly} hidden>
            {readOnly}
          </span>
        ) : null}
        <span className="text-sm text-ink-muted">{wordCount(draft.text)}</span>
        <div
          role="group"
          aria-label="View"
          className="ml-auto inline-flex rounded-md border"
        >
          {(["split", "source", "preview"] as const).map((option) => (
            <Button
              key={option}
              variant={view === option ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={view === option}
              onClick={() => {
                setView(option);
              }}
            >
              {VIEWS[option]}
            </Button>
          ))}
        </div>
        {actions}
      </div>
      <div className="flex flex-col gap-2 px-6 py-2 empty:hidden">
        {draft.conflict ? (
          <div
            ref={conflict}
            role="alert"
            tabIndex={-1}
            className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm outline-none focus-visible:ring-[3px] focus-visible:ring-accent/50"
          >
            <TriangleAlert
              aria-hidden
              className="size-4 shrink-0 text-warning"
            />
            <span className="flex-1">{file} changed on disk</span>
            <Button variant="outline" size="sm" onClick={draft.reload}>
              Reload
            </Button>
            <Button variant="outline" size="sm" onClick={draft.keepMine}>
              Keep mine
            </Button>
          </div>
        ) : null}
        {draft.error ? (
          <p
            role="alert"
            className="flex items-center gap-2 text-sm text-danger"
          >
            <CircleAlert aria-hidden className="size-4" />
            Couldn't save: {draft.error}. Edit again or press Ctrl+S to retry.
          </p>
        ) : null}
        {notices}
      </div>
      <div
        className={
          view === "split"
            ? "grid min-h-0 flex-1 grid-cols-2"
            : "grid min-h-0 flex-1"
        }
      >
        {view !== "preview" ? (
          <textarea
            ref={source}
            aria-describedby={readOnly !== null ? whyReadOnly : undefined}
            aria-label={`${file} source`}
            value={draft.text}
            placeholder={placeholder}
            readOnly={readOnly !== null}
            spellCheck
            onChange={(event) => {
              draft.setText(event.target.value);
            }}
            onKeyDown={(event) => {
              if (event.key === "s" && (event.ctrlKey || event.metaKey)) {
                event.preventDefault();
                draft.saveNow();
              }
            }}
            className="h-full min-h-0 resize-none overflow-auto border-r bg-surface px-6 py-4 font-mono text-sm outline-none placeholder:text-ink-muted/60 focus-visible:ring-[3px] focus-visible:ring-accent/50 focus-visible:ring-inset"
          />
        ) : null}
        {view !== "source" ? (
          <section
            aria-label="Preview"
            className="h-full min-h-0 overflow-auto bg-surface px-8 py-4"
          >
            {draft.text.trim() === "" ? (
              <p className="text-sm text-ink-muted">Nothing to preview yet.</p>
            ) : (
              <Markdown source={draft.text} htmlAsText={htmlAsText} />
            )}
          </section>
        ) : null}
      </div>
    </>
  );
}
