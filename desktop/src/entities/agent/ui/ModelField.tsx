import { useMutation, type UseQueryResult } from "@tanstack/react-query";
import { useId } from "react";

import { cn } from "@/shared/lib";
import { describedBy, Field, Input, ReasonButton } from "@/shared/ui";

import { backendLabel } from "../model/labels";
import {
  testModel,
  useModelSuggestions,
  type ModelSuggestions,
  type ModelTestResult,
} from "../model/queries";

/** Where the suggestions came from, or why there are none (T82). */
function originText(
  list: UseQueryResult<ModelSuggestions>,
  from: string,
): string {
  if (list.isPending) {
    return "Loading model suggestions…";
  }
  if (list.isError) {
    return `No suggestions (${list.error.message}); type a model name.`;
  }
  const { source, version, reason } = list.data;
  if (source === "live") {
    return `Suggestions fetched live from ${from}.`;
  }
  if (source === "shipped") {
    return `Suggestions shipped with SpoolHQ (list ${version ?? "?"}).`;
  }
  return `No suggestions: ${reason ?? "none found"}. Type a model name.`;
}

function Outcome({ result }: { result: ModelTestResult }) {
  const mismatch =
    result.outcome === "works" &&
    result.model_used !== null &&
    result.model_used !== result.model_requested;
  const tone =
    result.outcome !== "works"
      ? "text-danger"
      : mismatch
        ? "text-warning"
        : "text-success";
  return (
    <p role="status" className={cn("text-sm", tone)}>
      {mismatch ? `Model mismatch: ${result.message}.` : `${result.message}.`}
    </p>
  );
}

/**
 * A role's model: typeable, with the backend's suggestions as a dropdown (a value not
 * in the list is kept), where they came from, and a Test button. An empty model, with
 * no backend default either, is flagged: a run refuses to start without one (T81). Without
 * a `project` it is the default of new projects, where none is fine.
 */
export function ModelField({
  project,
  label,
  backend,
  value,
  fallback,
  baseUrl,
  effort = "",
  error,
  onChange,
}: {
  project: string | null;
  label: string;
  backend: string;
  value: string;
  /** The backend's default model, used when `value` is empty. */
  fallback: string;
  baseUrl: string;
  /** The level the test asks for; empty for the model's default. */
  effort?: string;
  error: string | null;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const title = backendLabel(backend).title;
  const list = useModelSuggestions(project, backend, baseUrl);
  const test = useMutation({
    mutationFn: (model: string) =>
      testModel(project, {
        backend,
        model,
        base_url: baseUrl || null,
        ...(effort ? { effort } : {}),
      }),
  });
  const model = value.trim() || fallback.trim();
  const missing =
    model || project === null
      ? null
      : `No model set: a run will refuse to start. Pick or type one, or set the ${title} default model under Advanced.`;
  return (
    <div className="flex flex-col gap-1.5">
      <Field
        id={id}
        label={label}
        hint={
          fallback.trim() && !value.trim()
            ? `Empty: uses the ${title} default, ${fallback.trim()}.`
            : undefined
        }
        error={error}
      >
        <div className="flex gap-2">
          <Input
            id={id}
            list={`${id}-models`}
            value={value}
            placeholder={fallback.trim() || "Pick or type a model"}
            aria-invalid={!!(error ?? missing)}
            aria-describedby={[
              describedBy(id),
              missing && `${id}-missing`,
              `${id}-origin`,
            ]
              .filter(Boolean)
              .join(" ")}
            onChange={(event) => {
              test.reset();
              onChange(event.target.value);
            }}
          />
          <datalist id={`${id}-models`}>
            {(list.data?.models ?? []).map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
          <ReasonButton
            variant="outline"
            reason={model ? null : "Set a model first: the test runs with it."}
            disabled={test.isPending}
            aria-label={`Test ${label}`}
            onClick={() => {
              test.mutate(model);
            }}
          >
            {test.isPending ? "Testing…" : "Test"}
          </ReasonButton>
        </div>
      </Field>
      {/* Not role="alert": it is a standing state, not news, on every role at once. */}
      {missing ? (
        <p id={`${id}-missing`} className="text-sm text-danger">
          {missing}
        </p>
      ) : null}
      <p id={`${id}-origin`} className="text-sm text-ink-muted">
        {originText(list, baseUrl ? "the endpoint" : `${title} for this login`)}
      </p>
      {test.data ? <Outcome result={test.data} /> : null}
      {test.isError ? (
        <p role="status" className="text-sm text-danger">
          {`Couldn't test: ${test.error.message}`}
        </p>
      ) : null}
    </div>
  );
}
