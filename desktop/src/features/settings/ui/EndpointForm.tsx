import { CircleCheck, LoaderCircle, OctagonX } from "lucide-react";
import { useId, useState, type SyntheticEvent } from "react";

import { timeAgo, formatTime } from "@/shared/lib";
import { Button, describedBy, Field, Input, ReasonButton } from "@/shared/ui";

import {
  saveEndpoint,
  testEndpoint,
  type Endpoint,
  type EndpointInput,
  type EndpointTestResult,
} from "../model/endpoints";

const SELECT =
  "h-9 rounded-md border bg-surface px-2 text-sm aria-invalid:border-danger";

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function Probe({
  label,
  probe,
}: {
  label: string;
  probe: EndpointTestResult["reachable"];
}) {
  const Icon = probe.passed ? CircleCheck : OctagonX;
  return (
    <p
      className={`flex items-start gap-1.5 ${probe.passed ? "text-success" : "text-danger"}`}
    >
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <span>
        <span className="font-medium">
          {label}: {probe.passed ? "passed" : "failed"}
        </span>
        <span className="text-ink-muted"> · {probe.message}</span>
      </span>
    </p>
  );
}

/** The two probe results, each as icon + label, and when they ran. */
export function ProbeResults({ result }: { result: EndpointTestResult }) {
  return (
    <div role="status" className="flex flex-col gap-1 text-sm">
      <Probe label="Reachable" probe={result.reachable} />
      {result.models?.length ? (
        <p className="pl-6 font-mono text-xs break-words text-ink-muted">
          {result.models.join(", ")}
        </p>
      ) : null}
      <Probe label="Calls tools" probe={result.calls_tools} />
      <p className="text-xs text-ink-muted" title={formatTime(result.at)}>
        Tested {timeAgo(result.at)}
      </p>
    </div>
  );
}

/** Add or edit one endpoint. The key is write-only: it is never read back. */
export function EndpointForm({
  endpoint,
  onDone,
}: {
  endpoint: Endpoint | null;
  onDone: () => void;
}) {
  const id = useId();
  const isNew = endpoint === null;
  const [name, setName] = useState(endpoint?.name ?? "");
  const [baseUrl, setBaseUrl] = useState(endpoint?.base_url ?? "");
  const [wireApi, setWireApi] = useState<EndpointInput["wire_api"]>(
    endpoint?.wire_api ?? "responses",
  );
  const [label, setLabel] = useState(endpoint?.label ?? "");
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tested, setTested] = useState<EndpointTestResult | null>(null);

  function input(): EndpointInput {
    return {
      name: name.trim(),
      base_url: baseUrl.trim(),
      wire_api: wireApi,
      label: label.trim() || null,
      key: key === "" ? null : key,
    };
  }

  async function act(doing: string, work: () => Promise<void>) {
    setBusy(doing);
    setError(null);
    try {
      await work();
    } catch (failure) {
      setError(message(failure));
    } finally {
      setBusy(null);
    }
  }

  function submit(event: SyntheticEvent) {
    event.preventDefault();
    const values = input();
    void act("Saving…", async () => {
      await saveEndpoint(values, isNew);
      setKey("");
      onDone();
    });
  }

  const missing =
    name.trim() === "" || baseUrl.trim() === ""
      ? "Fill in the name and base URL first"
      : null;

  return (
    <form
      onSubmit={submit}
      aria-label={isNew ? "New endpoint" : `Edit ${endpoint.name}`}
      className="flex flex-col gap-3 rounded-md border p-3"
    >
      <Field
        id={`${id}-name`}
        label="Name"
        hint={
          isNew
            ? "a-z, 0-9, _ and -. A project names the endpoint by this."
            : "An endpoint can't be renamed."
        }
      >
        <Input
          id={`${id}-name`}
          value={name}
          disabled={!isNew}
          spellCheck={false}
          className="font-mono"
          aria-describedby={describedBy(`${id}-name`)}
          onChange={(event) => {
            setName(event.target.value);
          }}
        />
      </Field>
      <Field
        id={`${id}-url`}
        label="Base URL"
        hint="The API root, such as http://127.0.0.1:8080/v1. Plain http only on localhost."
      >
        <Input
          id={`${id}-url`}
          value={baseUrl}
          spellCheck={false}
          className="font-mono"
          aria-describedby={describedBy(`${id}-url`)}
          onChange={(event) => {
            setBaseUrl(event.target.value);
          }}
        />
      </Field>
      <Field
        id={`${id}-wire`}
        label="Wire API"
        hint="Responses is what Codex speaks. Pick Chat only for a server without /responses."
      >
        <select
          id={`${id}-wire`}
          className={SELECT}
          value={wireApi}
          aria-describedby={describedBy(`${id}-wire`)}
          onChange={(event) => {
            setWireApi(event.target.value as EndpointInput["wire_api"]);
          }}
        >
          <option value="responses">Responses (/responses)</option>
          <option value="chat">Chat completions (/chat/completions)</option>
        </select>
      </Field>
      <Field id={`${id}-label`} label="Label (optional)">
        <Input
          id={`${id}-label`}
          value={label}
          onChange={(event) => {
            setLabel(event.target.value);
          }}
        />
      </Field>
      <Field
        id={`${id}-key`}
        label="API key"
        hint="Stored in your system keychain and never shown again. A local server that needs no key still needs a placeholder, such as local."
      >
        <Input
          id={`${id}-key`}
          type="password"
          autoComplete="off"
          spellCheck={false}
          className="font-mono"
          placeholder={
            endpoint?.key_set
              ? "Saved · paste a new value to replace it"
              : "Not set"
          }
          value={key}
          aria-describedby={describedBy(`${id}-key`)}
          onChange={(event) => {
            setKey(event.target.value);
          }}
        />
      </Field>
      {tested ? <ProbeResults result={tested} /> : null}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      <div className="flex gap-2">
        <ReasonButton type="submit" reason={busy ?? missing}>
          {busy === "Saving…" ? (
            <LoaderCircle aria-hidden className="animate-spin" />
          ) : null}
          Save
        </ReasonButton>
        <ReasonButton
          type="button"
          variant="outline"
          reason={busy ?? missing}
          onClick={() => {
            const values = input();
            void act("Testing…", async () => {
              setTested(await testEndpoint(values));
            });
          }}
        >
          {busy === "Testing…" ? (
            <LoaderCircle aria-hidden className="animate-spin" />
          ) : null}
          Test
        </ReasonButton>
        <Button type="button" variant="ghost" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}
