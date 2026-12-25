import { useQueryClient } from "@tanstack/react-query";
import {
  CircleCheck,
  FileText,
  Info,
  LoaderCircle,
  Lock,
  RotateCw,
  SquareSlash,
  TriangleAlert,
} from "lucide-react";
import { useCallback, useState } from "react";

import {
  saveUiText,
  uiProblemText,
  usePlan,
  useUiReferences,
  useUiSpec,
  useUiText,
  type UiText,
} from "@/entities/plan";
import type { SpecFile } from "@/entities/project";
import { DaemonError, queryKeys } from "@/shared/api";
import { Button, EmptyState } from "@/shared/ui";

import { useAutosave } from "../model/autosave";
import { ReferenceImages } from "./ReferenceImages";
import { TextEditor } from "./TextEditor";

const UI_FILE = "UI.md";

function Loading({ what }: { what: string }) {
  return (
    <p className="flex items-center gap-2 px-6 py-4 text-sm text-ink-muted">
      <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
      Loading {what}…
    </p>
  );
}

function Failed({
  what,
  error,
  onRetry,
}: {
  what: string;
  error: Error;
  onRetry: () => void;
}) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-2 px-6 py-4 text-sm"
    >
      <p className="text-danger">
        Couldn't load {what}: {error.message}
      </p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        <RotateCw aria-hidden />
        Retry
      </Button>
    </div>
  );
}

/** The Spec tab's UI part: the reference images, then the UI spec's text with its errors. */
export function UiSpecPart({ project }: { project: string }) {
  const images = useUiReferences(project);
  if (images.data && !images.data.enabled) {
    return (
      <div className="p-6">
        <EmptyState
          icon={<SquareSlash aria-hidden />}
          title="No UI spec"
          description="The UI spec is turned off in project.yaml"
        />
      </div>
    );
  }
  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-auto">
      {images.isPending ? (
        <Loading what="the images" />
      ) : images.isError ? (
        <Failed
          what="the images"
          error={images.error}
          onRetry={() => void images.refetch()}
        />
      ) : (
        <ReferenceImages project={project} found={images.data} />
      )}
      <Text project={project} />
    </div>
  );
}

function Text({ project }: { project: string }) {
  const text = useUiText(project);
  if (text.isPending) {
    return <Loading what="the UI spec" />;
  }
  if (text.isError) {
    const { error } = text;
    return error instanceof DaemonError &&
      error.detail.kind === "api" &&
      error.detail.status === 404 ? (
      <div className="px-6 py-4">
        <EmptyState
          icon={<FileText aria-hidden />}
          title="No UI spec yet"
          description="Generate a plan first; SpoolHQ writes it before the tickets"
        />
      </div>
    ) : (
      <Failed
        what="the UI spec"
        error={error}
        onRetry={() => void text.refetch()}
      />
    );
  }
  return <Editor project={project} loaded={text.data} />;
}

function Editor({ project, loaded }: { project: string; loaded: UiText }) {
  const queryClient = useQueryClient();
  const plan = usePlan(project).data;
  const generated = plan?.generated_at ?? null;
  // The draft plan that was there when the text was last edited.
  const [edited, setEdited] = useState<{ plan: string | null } | null>(null);
  const refresh = useCallback(
    () =>
      // The text, its errors, and the plan's problems that come from it.
      queryClient.invalidateQueries({ queryKey: queryKeys.tickets(project) }),
    [project, queryClient],
  );
  const save = useCallback(
    (content: string, etag: string) => saveUiText(project, content, etag),
    [project],
  );
  const onDisk = useCallback(
    (file: SpecFile, saved: boolean) => {
      const key = queryKeys.uiText(project);
      // An answer from before the save would put the old text back.
      void queryClient.cancelQueries({ queryKey: key }).then(() => {
        queryClient.setQueryData<UiText>(key, (old) => ({
          ...file,
          readOnly: old?.readOnly ?? null,
        }));
        void refresh();
      });
      if (saved) {
        setEdited({ plan: generated });
      }
    },
    [generated, project, queryClient, refresh],
  );
  const onFailed = useCallback(() => void refresh(), [refresh]);
  const draft = useAutosave({ loaded, save, onDisk, onFailed });
  const { readOnly } = loaded;

  return (
    <section
      aria-label="UI spec"
      className="flex min-h-[32rem] flex-1 flex-col border-t"
    >
      <TextEditor
        file={UI_FILE}
        draft={draft}
        readOnly={readOnly}
        htmlAsText
        notices={
          <>
            {readOnly !== null ? (
              <p className="flex items-center gap-2 text-sm">
                <Lock aria-hidden className="size-4 shrink-0 text-ink-muted" />
                {readOnly}
              </p>
            ) : null}
            {plan?.state === "draft" && edited?.plan === generated ? (
              <p className="flex items-center gap-2 text-sm">
                <Info aria-hidden className="size-4 shrink-0 text-accent" />
                The tickets don't change with this text. If you add or remove a
                screen, generate the plan again.
              </p>
            ) : null}
          </>
        }
      />
      <Problems project={project} />
    </section>
  );
}

function Problems({ project }: { project: string }) {
  const spec = useUiSpec(project);
  if (spec.isPending) {
    return <Loading what="its errors" />;
  }
  if (spec.isError) {
    return (
      <Failed
        what="its errors"
        error={spec.error}
        onRetry={() => void spec.refetch()}
      />
    );
  }
  const { problems } = spec.data;
  return problems.length === 0 ? (
    <p className="flex items-center gap-2 border-t px-6 py-3 text-sm">
      <CircleCheck aria-hidden className="size-4 text-success" />
      No errors
    </p>
  ) : (
    <div className="flex gap-2 border-t bg-warning/10 px-6 py-3 text-sm">
      <TriangleAlert
        aria-hidden
        className="mt-0.5 size-4 shrink-0 text-warning"
      />
      <ul aria-label="Errors in the UI spec" className="min-w-0">
        {problems.map((problem) => (
          <li
            key={`${String(problem.line)}:${problem.message}`}
            className="break-words"
          >
            {uiProblemText(problem)}
          </li>
        ))}
      </ul>
    </div>
  );
}
