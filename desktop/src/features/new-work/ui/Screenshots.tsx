import { CircleCheck, ImagePlus, X } from "lucide-react";
import { useRef } from "react";

import type { BriefKind } from "@/entities/feature";
import { IMAGE_VIEWS, useUiReferences } from "@/entities/plan";
import { Button, ReasonButton } from "@/shared/ui";

import { OFF, useShotsBlocker } from "../model/blocker";
import type { Shot } from "../model/shots";

/** The screenshots that go with the brief. No previews: the CSP allows no image but the
 * app's own. */
export function Screenshots({
  project,
  kind,
  shots,
  sent,
  refused,
  busy,
  onAdd,
  onChange,
}: {
  project: string;
  kind: BriefKind;
  shots: readonly Shot[];
  /** The ids of those that are in the repository already. */
  sent: readonly number[];
  /** Why files weren't taken. */
  refused: readonly string[];
  busy: string | null;
  onAdd: (files: File[]) => void;
  onChange: (shots: Shot[]) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  const references = useUiReferences(project);
  const blocker = useShotsBlocker(project, kind);
  return (
    <section aria-label="Screenshots" className="flex flex-col gap-2 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="font-medium">
          Screenshots{" "}
          <span className="font-normal text-ink-muted">(optional)</span>
        </h3>
        <ReasonButton
          type="button"
          variant="outline"
          size="sm"
          reason={busy ?? blocker}
          onClick={() => {
            picker.current?.click();
          }}
        >
          <ImagePlus aria-hidden />
          Add screenshots
        </ReasonButton>
        {blocker === null ? (
          <span className="text-ink-muted">or drop or paste them here</span>
        ) : null}
        <input
          ref={picker}
          type="file"
          multiple
          accept=".png,.jpg,.jpeg,image/png,image/jpeg"
          aria-label="Screenshots to add"
          tabIndex={-1}
          className="sr-only"
          onChange={(event) => {
            onAdd([...(event.target.files ?? [])]);
            event.target.value = ""; // the same file can be picked again
          }}
        />
      </div>
      {shots.length > 0 ? (
        <ul
          aria-label="Chosen screenshots"
          className="flex flex-col divide-y rounded-md border"
        >
          {shots.map((shot) => {
            const added = sent.includes(shot.id);
            return (
              <li
                key={shot.id}
                className="flex flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2"
              >
                <span className="min-w-0 flex-1 break-all">{shot.name}</span>
                {added ? (
                  <>
                    <span className="text-ink-muted">
                      {IMAGE_VIEWS[shot.view]}
                    </span>
                    <span className="flex items-center gap-1.5 text-success">
                      <CircleCheck aria-hidden className="size-4" />
                      Added
                    </span>
                  </>
                ) : (
                  <>
                    <select
                      aria-label={`What ${shot.name} shows`}
                      disabled={busy !== null}
                      className="h-8 rounded-md border bg-surface px-2 text-sm disabled:opacity-50"
                      value={shot.view}
                      onChange={(event) => {
                        const view = event.target.value as Shot["view"];
                        onChange(
                          shots.map((s) =>
                            s.id === shot.id ? { ...s, view } : s,
                          ),
                        );
                      }}
                    >
                      {Object.entries(IMAGE_VIEWS).map(([value, label]) => (
                        <option key={value} value={value}>
                          {label}
                        </option>
                      ))}
                    </select>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Remove ${shot.name}`}
                      disabled={busy !== null}
                      onClick={() => {
                        onChange(shots.filter((s) => s.id !== shot.id));
                      }}
                    >
                      <X aria-hidden />
                    </Button>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      ) : null}
      {refused.length > 0 ? (
        <ul role="alert" className="text-danger">
          {refused.map((line, index) => (
            <li key={index} className="break-words">
              Not added: {line}
            </li>
          ))}
        </ul>
      ) : null}
      <p className="break-words text-ink-muted">
        {blocker === OFF
          ? `${OFF}.`
          : `${kind === "bug" ? "The planner sees them. " : ""}Screenshots are committed to ${references.data?.folder ?? "docs/ui/references"} in the repository.`}
      </p>
    </section>
  );
}
