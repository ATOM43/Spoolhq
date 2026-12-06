import { useMutation } from "@tanstack/react-query";
import {
  CircleCheck,
  CircleDashed,
  LoaderCircle,
  OctagonX,
  RotateCw,
  TriangleAlert,
} from "lucide-react";
import { useId, useState } from "react";

import {
  openSettings,
  setContextWindow,
  useEndpoints,
  useRefreshEndpoints,
  type Endpoint,
} from "@/features/settings";
import { backendLabel } from "@/entities/agent";
import { Button, describedBy, Field, Input, ReasonButton } from "@/shared/ui";

import { ENDPOINT_BACKEND, type RoleFields } from "../model/agents-form";
import { backendText, chatText, missingText } from "../model/endpoint-text";

const SELECT =
  "h-9 rounded-md border bg-surface px-2 text-sm aria-invalid:border-danger disabled:bg-surface-sunken disabled:text-ink-muted disabled:cursor-not-allowed";

function Problem({ id, text }: { id?: string; text: string }) {
  return (
    <p id={id} className="flex items-start gap-1.5 text-sm text-danger">
      <OctagonX aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>{text}</span>
    </p>
  );
}

function SettingsLink() {
  return (
    <Button
      variant="link"
      size="sm"
      className="w-fit px-0"
      onClick={() => {
        openSettings("agents");
      }}
    >
      Open Settings → Agents
    </Button>
  );
}

/** The endpoint's last Test, as icon + label. */
function LastTest({ endpoint }: { endpoint: Endpoint }) {
  const test = endpoint.last_test;
  if (!test) {
    return (
      <p className="flex items-center gap-1.5 text-sm text-ink-muted">
        <CircleDashed aria-hidden className="size-4" />
        Not tested yet
      </p>
    );
  }
  const failed = [test.reachable, test.calls_tools].find((p) => !p.passed);
  if (!failed) {
    return (
      <p className="flex items-center gap-1.5 text-sm text-success">
        <CircleCheck aria-hidden className="size-4" />
        Last test passed: reachable, calls tools
      </p>
    );
  }
  return (
    <p className="flex items-start gap-1.5 text-sm text-warning">
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>Last test failed: {failed.message}</span>
    </p>
  );
}

/** A role's model from its endpoint's stored list; typeable when the list is empty. */
function ModelPicker({
  label,
  endpoint,
  reason,
  loading,
  value,
  onChange,
}: {
  label: string;
  endpoint: Endpoint | null;
  /** Why there is nothing to pick yet; disables the dropdown. */
  reason: string | null;
  loading: boolean;
  value: string;
  onChange: (value: string) => void;
}) {
  const id = useId();
  const models = endpoint?.last_test?.models ?? [];
  if (endpoint && !reason && models.length === 0) {
    return (
      <Field
        id={id}
        label={label}
        hint="This endpoint's last test listed no models. Type one, or run Test in Settings → Agents to fetch the list."
      >
        <Input
          id={id}
          value={value}
          placeholder="Type a model"
          aria-describedby={describedBy(id)}
          onChange={(event) => {
            onChange(event.target.value);
          }}
        />
      </Field>
    );
  }
  const options =
    value && !models.includes(value) ? [value, ...models] : models;
  return (
    <Field id={id} label={label} hint={reason ?? undefined}>
      <select
        id={id}
        className={SELECT}
        value={reason ? "" : value}
        disabled={reason !== null}
        aria-describedby={reason ? describedBy(id) : undefined}
        onChange={(event) => {
          onChange(event.target.value);
        }}
      >
        <option value="">
          {loading
            ? "Loading models…"
            : reason
              ? "No endpoint chosen"
              : "Choose a model…"}
        </option>
        {reason
          ? null
          : options.map((name) => (
              <option key={name} value={name}>
                {models.includes(name) ? name : `${name} (not in its list)`}
              </option>
            ))}
      </select>
    </Field>
  );
}

/** A model's context window, saved on this machine's endpoint, not in the project. */
function ContextWindow({
  endpoint,
  model,
}: {
  endpoint: Endpoint | null;
  model: string;
}) {
  const id = useId();
  const refresh = useRefreshEndpoints();
  const saved = (endpoint && model && endpoint.context_windows[model]) || null;
  const [text, setText] = useState(saved ? String(saved) : "");
  const save = useMutation({
    mutationFn: () =>
      setContextWindow(
        endpoint?.name ?? "",
        model,
        text.trim() ? Number(text) : null,
      ),
    onSuccess: () => void refresh(),
  });
  const number = text.trim() ? Number(text) : null;
  const invalid = number !== null && (!Number.isInteger(number) || number < 1);
  const reason =
    !endpoint || !model
      ? "Choose an endpoint and a model first."
      : invalid
        ? "Enter a whole number of tokens."
        : number === saved
          ? "Nothing to save."
          : null;
  return (
    <div className="flex flex-col gap-1.5">
      <Field
        id={id}
        label="Context window (tokens, optional)"
        hint="Kept for this model on this machine's endpoint, not in project.yaml. Empty lets Codex use its own default."
        error={invalid ? "Enter a whole number of tokens." : null}
      >
        <div className="flex gap-2">
          <Input
            id={id}
            inputMode="numeric"
            value={text}
            placeholder={saved ? String(saved) : "e.g. 32768"}
            disabled={!endpoint || !model}
            aria-invalid={invalid}
            aria-describedby={describedBy(id)}
            onChange={(event) => {
              save.reset();
              setText(event.target.value);
            }}
          />
          <ReasonButton
            variant="outline"
            reason={reason}
            disabled={save.isPending}
            onClick={() => {
              save.mutate();
            }}
          >
            {save.isPending ? "Saving…" : "Save"}
          </ReasonButton>
        </div>
      </Field>
      {save.isSuccess ? (
        <p
          role="status"
          className="flex items-center gap-1.5 text-sm text-success"
        >
          <CircleCheck aria-hidden className="size-4" />
          Saved on this machine
        </p>
      ) : null}
      {save.isError ? (
        <Problem text={`Couldn't save: ${save.error.message}`} />
      ) : null}
    </div>
  );
}

/**
 * Whether a role runs through its backend's own login or a custom endpoint from this
 * machine's Settings (T84), and if so which endpoint and model. Only Codex can; a saved
 * endpoint that is gone or unusable stays selected and is shown as an error by name.
 */
export function EndpointFields({
  title,
  backend,
  fields,
  onChange,
}: {
  title: string;
  /** The role's backend, the default resolved. */
  backend: string;
  fields: RoleFields;
  onChange: (fields: RoleFields) => void;
}) {
  const id = useId();
  const endpoints = useEndpoints();
  if (backend !== ENDPOINT_BACKEND && !fields.custom) {
    return null;
  }
  const list = endpoints.data ?? [];
  const chosen = list.find((e) => e.name === fields.endpoint) ?? null;
  const missing = fields.endpoint !== "" && endpoints.isSuccess && !chosen;
  const chat = chosen?.wire_api === "chat";
  const problem =
    fields.custom && fields.endpoint
      ? backend !== ENDPOINT_BACKEND
        ? backendText(backend, fields.endpoint)
        : missing
          ? missingText(fields.endpoint)
          : chat
            ? chatText(fields.endpoint)
            : null
      : null;
  const modelReason = endpoints.isPending
    ? "Loading this machine's endpoints…"
    : endpoints.isError
      ? "Couldn't load this machine's endpoints, so there are no models to list."
      : !fields.endpoint
        ? "Choose an endpoint first: its models come from its last test."
        : problem
          ? "This endpoint can't be used; see above."
          : null;

  let picker;
  if (endpoints.isPending) {
    picker = (
      <p
        className="flex items-center gap-1.5 text-sm text-ink-muted"
        role="status"
      >
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Loading this machine's endpoints…
      </p>
    );
  } else if (endpoints.isError) {
    picker = (
      <div className="flex flex-col gap-1">
        <Problem text={`Couldn't load endpoints: ${endpoints.error.message}`} />
        <Button
          variant="outline"
          size="sm"
          className="w-fit"
          onClick={() => void endpoints.refetch()}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  } else if (list.length === 0 && !fields.endpoint) {
    picker = (
      <div className="flex flex-col gap-1">
        <p className="flex items-center gap-1.5 text-sm text-ink-muted">
          <CircleDashed aria-hidden className="size-4" />
          No custom endpoints on this machine yet.
        </p>
        <SettingsLink />
      </div>
    );
  } else {
    picker = (
      <Field id={`${id}-endpoint`} label={`${title} endpoint`}>
        <select
          id={`${id}-endpoint`}
          className={SELECT}
          value={fields.endpoint}
          aria-invalid={problem ? true : undefined}
          aria-describedby={problem ? `${id}-problem` : undefined}
          onChange={(event) => {
            const next = list.find((e) => e.name === event.target.value);
            const keep = next?.last_test?.models?.includes(fields.model);
            onChange({
              ...fields,
              endpoint: event.target.value,
              model: keep ? fields.model : "",
            });
          }}
        >
          <option value="">Choose an endpoint…</option>
          {missing ? (
            <option value={fields.endpoint}>
              {fields.endpoint} (not defined on this machine)
            </option>
          ) : null}
          {list.map((e) => (
            <option
              key={e.name}
              value={e.name}
              disabled={e.wire_api === "chat"}
            >
              {e.label ?? e.name}
              {e.wire_api === "chat"
                ? " (unusable with Codex: wire API chat)"
                : ""}
            </option>
          ))}
        </select>
      </Field>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <Field id={`${id}-via`} label={`${title} runs through`}>
        <select
          id={`${id}-via`}
          className={SELECT}
          value={fields.custom ? "custom" : "login"}
          onChange={(event) => {
            const custom = event.target.value === "custom";
            onChange({
              ...fields,
              custom,
              endpoint: custom ? fields.endpoint : "",
              model: "",
            });
          }}
        >
          <option value="login">
            {backendLabel(backend).title}'s own login
          </option>
          <option value="custom">A custom endpoint</option>
        </select>
      </Field>
      {fields.custom ? (
        <>
          {picker}
          {problem ? (
            <div className="flex flex-col gap-1">
              <Problem id={`${id}-problem`} text={problem} />
              {missing ? <SettingsLink /> : null}
            </div>
          ) : chosen ? (
            <LastTest endpoint={chosen} />
          ) : null}
          {list.some((e) => e.wire_api === "chat") && !chat ? (
            <p className="text-xs text-ink-muted">
              Endpoints on wire API chat can't be chosen: Codex accepts
              responses only.
            </p>
          ) : null}
          <ModelPicker
            label={`${title} model`}
            endpoint={problem ? null : chosen}
            reason={modelReason}
            loading={endpoints.isPending}
            value={fields.model}
            onChange={(model) => {
              onChange({ ...fields, model });
            }}
          />
          <ContextWindow
            key={`${chosen?.name ?? ""}/${fields.model}`}
            endpoint={problem ? null : chosen}
            model={fields.model}
          />
        </>
      ) : null}
    </div>
  );
}
