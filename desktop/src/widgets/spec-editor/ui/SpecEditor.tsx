import { useQueryClient } from "@tanstack/react-query";
import { FileUp, LoaderCircle, RotateCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import {
  saveSpec,
  SPEC_FILE,
  useContextView,
  useSpec,
  type ProjectDetail,
  type SpecFile,
} from "@/entities/project";
import {
  isPlanning,
  planFailure,
  useGeneratePlan,
  usePlan,
} from "@/entities/plan";
import type { WorkBlocker } from "@/features/new-work";
import { useStartBlocker } from "@/features/settings";
import { queryKeys } from "@/shared/api";
import { Button, ConfirmDialog, ReasonButton } from "@/shared/ui";

import { useAutosave } from "../model/autosave";
import {
  planBlocker,
  saveBlocker,
  WRITING,
  type SpecBlockers,
} from "../model/plan";
import { ContextPanel } from "./ContextPanel";
import { PlanButton, PlanFailure } from "./PlanBar";
import { TextEditor, type TextEditorHandle } from "./TextEditor";

export const STARTER_OUTLINE = `# Objective
What should exist when this project is done?

# Background
Who it is for, and what already exists.

# Requirements
- …

# Deliverables
- …`;

export interface SpecEditorProps {
  project: ProjectDetail;
  /** The editor is what the user sees: another tab or part isn't open instead. */
  active?: boolean;
  /** Planning… View: go to the Tickets tab. */
  onViewPlan: () => void;
  onNewWork: () => void;
  /** Why a feature can't be planned now, as far as the app knows. */
  blockerFor: (id: string | null) => WorkBlocker | null;
  /** What the text's state stands in the way of; must be stable. */
  onBlockers: (blockers: SpecBlockers) => void;
}

/** V2 · Spec tab: CONTEXT.md with a live preview, autosave, and Generate plan or New
 * work. */
export function SpecEditor(props: SpecEditorProps) {
  const spec = useSpec(props.project.name);
  if (spec.isPending) {
    return (
      <p className="flex items-center gap-2 p-4 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Loading {SPEC_FILE}…
      </p>
    );
  }
  if (spec.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 p-4 text-sm">
        <p className="text-danger">
          Couldn't load {SPEC_FILE}: {spec.error.message}
        </p>
        <Button variant="outline" size="sm" onClick={() => void spec.refetch()}>
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  return <Editor {...props} loaded={spec.data} />;
}

function Editor({
  project,
  active = true,
  onViewPlan,
  onNewWork,
  blockerFor,
  onBlockers,
  loaded,
}: SpecEditorProps & { loaded: SpecFile }) {
  const queryClient = useQueryClient();
  const { name } = project;
  const save = useCallback(
    (content: string, etag: string) => saveSpec(name, content, etag),
    [name],
  );
  const onDisk = useCallback(
    (file: SpecFile, saved: boolean) => {
      // So a remount starts from what is on disk now, not from the first load.
      queryClient.setQueryData(queryKeys.spec(name), file);
      if (saved) {
        // has_spec (the Run next reason) may have changed.
        void queryClient.invalidateQueries({
          queryKey: queryKeys.project(name),
        });
      }
    },
    [name, queryClient],
  );
  const draft = useAutosave({ loaded, save, onDisk });
  const generate = useGeneratePlan(project.name);
  const plan = usePlan(project.name).data;
  const agent = useStartBlocker(project.name);
  const context = useContextView(name);
  const { refetch } = context;
  const wasActive = useRef(active);
  useEffect(() => {
    if (active && !wasActive.current) {
      void refetch(); // the tab was opened again
    }
    wasActive.current = active;
  }, [active, refetch]);
  const editor = useRef<TextEditorHandle>(null);
  const writing = context.data?.job?.state === "running" ? WRITING : null;
  const blocker =
    writing ?? planBlocker(project, draft.text, draft.state) ?? agent;
  const unsaved = writing ?? saveBlocker(draft.state);
  useEffect(() => {
    onBlockers({ everything: blocker, feature: unsaved });
  }, [blocker, unsaved, onBlockers]);
  const failure =
    generate.error?.message ?? (generate.isPending ? null : planFailure(plan));
  // Retry plans the same again: what was just refused, or what the last run planned.
  const failed = generate.error
    ? generate.variables
    : (plan?.run?.feature ?? null);
  const fileInput = useRef<HTMLInputElement>(null);
  const [importing, setImporting] = useState<{
    name: string;
    text: string;
  } | null>(null);
  // Read in the webview: no file-system permission, and the text goes through autosave.
  const importFile = (file: File) => {
    const reader = new FileReader();
    reader.onload = () => {
      const text = typeof reader.result === "string" ? reader.result : "";
      if (draft.text.trim() === "") {
        draft.setText(text);
      } else {
        setImporting({ name: file.name, text });
      }
    };
    reader.readAsText(file);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {context.data ? (
        <ContextPanel
          project={name}
          view={context.data}
          draft={draft}
          active={active}
          onWrite={() => editor.current?.write()}
          onConflict={() => editor.current?.focusConflict()}
        />
      ) : context.isError && project.context ? (
        // Without it the project itself can't be read, which its page says.
        <div
          role="alert"
          className="flex items-center gap-2 border-b px-6 py-2 text-sm text-danger"
        >
          Couldn't read the state of {SPEC_FILE}: {context.error.message}
          <Button variant="outline" size="sm" onClick={() => void refetch()}>
            <RotateCw aria-hidden />
            Retry
          </Button>
        </div>
      ) : null}
      <TextEditor
        ref={editor}
        file={SPEC_FILE}
        draft={draft}
        readOnly={writing}
        placeholder={writing === null ? STARTER_OUTLINE : undefined}
        actions={
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".md,text/markdown"
              aria-label="Markdown file to import"
              tabIndex={-1}
              className="sr-only"
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) {
                  importFile(file);
                }
                event.target.value = ""; // the same file can be picked again
              }}
            />
            <ReasonButton
              variant="ghost"
              size="sm"
              reason={writing}
              onClick={() => {
                fileInput.current?.click();
              }}
            >
              <FileUp aria-hidden />
              Import .md
            </ReasonButton>
            <PlanButton
              project={project}
              planning={isPlanning(plan)}
              blocker={blocker}
              pending={generate.isPending}
              onGenerate={() => {
                generate.mutate(null);
              }}
              onNewWork={onNewWork}
              onViewPlan={onViewPlan}
            />
          </>
        }
        notices={
          <>
            {failure ? (
              <PlanFailure
                project={project.name}
                feature={failed}
                reason={failure}
                blocker={
                  failed === null
                    ? blocker
                    : (blockerFor(failed)?.reason ?? null)
                }
                onRetry={() => {
                  generate.mutate(failed);
                }}
              />
            ) : null}

            {draft.text === "" && writing === null ? (
              <p className="text-sm text-ink-muted">
                Paste an existing task description or start from this outline.
              </p>
            ) : null}
          </>
        }
      />
      <ConfirmDialog
        open={importing !== null}
        title={`Replace the spec with ${importing?.name ?? "the file"}?`}
        consequence={`${SPEC_FILE} is replaced by the imported file and saved. The current text is lost.`}
        action="Replace spec"
        onCancel={() => {
          setImporting(null);
        }}
        onConfirm={() => {
          if (importing) {
            draft.setText(importing.text);
          }
          setImporting(null);
        }}
      />
    </div>
  );
}
