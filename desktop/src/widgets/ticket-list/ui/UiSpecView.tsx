import {
  BookOpen,
  ChevronRight,
  Circle,
  CirclePlus,
  LoaderCircle,
  PencilLine,
  RotateCw,
  TriangleAlert,
} from "lucide-react";
import { useState, type ReactNode } from "react";

import { useUiSpec, type UiSpec, uiProblemText } from "@/entities/plan";
import { Button, Dialog, Markdown } from "@/shared/ui";

const STATUS: Record<string, { icon: ReactNode; label: string }> = {
  existing: { icon: <Circle aria-hidden />, label: "Existing" },
  changed: { icon: <PencilLine aria-hidden />, label: "Changed" },
  new: { icon: <CirclePlus aria-hidden />, label: "New" },
};

/** The plan's UI spec, read-only: the summary, the assumptions, then each screen. All of
 * it is untrusted text. */
export function UiSpecView({
  project,
  onOpenUiSpec,
}: {
  project: string;
  onOpenUiSpec: () => void;
}) {
  const spec = useUiSpec(project);
  if (spec.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
        Loading the UI spec…
      </p>
    );
  }
  if (spec.isError) {
    return (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-danger">
          Couldn't load the UI spec: {spec.error.message}
        </p>
        <Button variant="outline" size="sm" onClick={() => void spec.refetch()}>
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  return <Parts spec={spec.data} onOpenUiSpec={onOpenUiSpec} />;
}

/** The way to the Spec tab's UI part, next to a `text` that names `UI.md`. */
export function UiSpecLink({
  text,
  onOpen,
}: {
  text: string;
  onOpen: () => void;
}) {
  return text.includes("UI.md") ? (
    <Button variant="link" size="sm" className="h-auto p-0" onClick={onOpen}>
      Open UI spec
    </Button>
  ) : null;
}

function Parts({
  spec,
  onOpenUiSpec,
}: {
  spec: UiSpec;
  onOpenUiSpec: () => void;
}) {
  const { sections, screens, problems } = spec;
  const assumptions = sections.find((s) => s.name === "Assumptions");
  return (
    <div className="flex min-w-0 flex-col gap-3 text-sm">
      {spec.no_ui == null && spec.summary ? (
        <p className="font-medium break-words">{spec.summary}</p>
      ) : null}
      {problems.length > 0 ? (
        <div className="flex gap-2 rounded-md border border-warning/40 bg-warning/10 p-3">
          <TriangleAlert
            aria-hidden
            className="mt-0.5 size-4 shrink-0 text-warning"
          />
          <div className="min-w-0">
            <p>
              Problems in {spec.path}:{" "}
              <UiSpecLink text={spec.path} onOpen={onOpenUiSpec} />
            </p>
            <ul aria-label="UI spec problems" className="mt-1">
              {problems.map((problem) => (
                <li key={problem.message} className="break-words">
                  {uiProblemText(problem)}
                </li>
              ))}
            </ul>
          </div>
        </div>
      ) : null}
      {spec.raw != null ? (
        <pre className="max-h-96 overflow-auto rounded-md border bg-surface-sunken p-3 font-mono text-xs whitespace-pre-wrap">
          {spec.raw}
        </pre>
      ) : spec.no_ui != null ? (
        <div>
          <p className="font-medium">No UI</p>
          <p className="break-words whitespace-pre-wrap">{spec.no_ui}</p>
        </div>
      ) : (
        <>
          <section aria-label="Assumptions">
            <h4 className="font-medium">Assumptions</h4>
            {assumptions?.text ? (
              <Markdown source={assumptions.text} htmlAsText />
            ) : (
              <p className="text-ink-muted">None.</p>
            )}
          </section>
          {screens.length === 0 ? (
            <p className="text-ink-muted">No screens.</p>
          ) : (
            <ul
              aria-label="Screens"
              className="flex flex-col divide-y rounded-md border"
            >
              {screens.map((screen) => (
                <Screen key={screen.id} screen={screen} />
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function Screen({ screen }: { screen: UiSpec["screens"][number] }) {
  const look = STATUS[screen.status];
  return (
    <li>
      <details className="group">
        <summary className="flex cursor-pointer list-none flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2">
          <ChevronRight aria-hidden className="size-3.5 group-open:rotate-90" />
          <span className="font-medium">{screen.id}</span>
          <span className="flex items-center gap-1 text-ink-muted [&_svg]:size-3.5">
            {look?.icon}
            {look?.label ?? screen.status}
          </span>
          <code className="min-w-0 font-mono text-xs break-all text-ink-muted">
            {screen.route ?? "No route"}
          </code>
        </summary>
        <div className="flex flex-col gap-2 px-3 pb-3">
          {screen.text ? (
            <Markdown source={screen.text} htmlAsText />
          ) : (
            <p className="text-ink-muted">Stays as it is; nothing to add.</p>
          )}
          {screen.references.map((reference) => (
            <p
              key={`${reference.path} ${reference.mark}`}
              className="text-xs break-all text-ink-muted"
            >
              Reference: {reference.path} ({reference.mark})
            </p>
          ))}
        </div>
      </details>
    </li>
  );
}

/** **Read UI spec** in the draft banner; nothing when the project has no UI spec. */
export function ReadUiSpec({
  project,
  onOpenUiSpec,
}: {
  project: string;
  onOpenUiSpec: () => void;
}) {
  const spec = useUiSpec(project);
  const [open, setOpen] = useState(false);
  if (!spec.data || spec.isError) {
    return null;
  }
  return (
    <>
      <Button
        variant="outline"
        onClick={() => {
          setOpen(true);
        }}
      >
        <BookOpen aria-hidden />
        Read UI spec
      </Button>
      <Dialog
        open={open}
        onClose={() => {
          setOpen(false);
        }}
        title="UI spec"
        className="max-w-3xl"
      >
        <UiSpecView project={project} onOpenUiSpec={onOpenUiSpec} />
        <div className="mt-6 flex justify-end">
          <Button
            variant="outline"
            onClick={() => {
              setOpen(false);
            }}
          >
            Close
          </Button>
        </div>
      </Dialog>
    </>
  );
}
