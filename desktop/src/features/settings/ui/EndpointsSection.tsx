import { CircleDashed, LoaderCircle, Plus, RotateCw } from "lucide-react";
import { useState } from "react";

import { Button, ConfirmDialog, EmptyState, ReasonButton } from "@/shared/ui";

import {
  deleteEndpoint,
  useEndpoints,
  useRefreshEndpoints,
  type Endpoint,
} from "../model/endpoints";

import { EndpointForm, ProbeResults } from "./EndpointForm";

function EndpointRow({
  endpoint,
  onEdit,
  onDelete,
}: {
  endpoint: Endpoint;
  onEdit: () => void;
  onDelete: () => void;
}) {
  return (
    <li className="flex flex-col gap-1.5 p-3 text-sm">
      <div className="flex items-baseline justify-between gap-2">
        <span className="font-medium">
          {endpoint.label ?? endpoint.name}
          {endpoint.label ? (
            <span className="ml-2 font-mono text-xs font-normal text-ink-muted">
              {endpoint.name}
            </span>
          ) : null}
        </span>
        <span className="flex gap-2">
          <Button variant="outline" size="sm" onClick={onEdit}>
            Edit
          </Button>
          <Button variant="outline" size="sm" onClick={onDelete}>
            Delete
          </Button>
        </span>
      </div>
      <p className="font-mono text-xs break-all text-ink-muted">
        {endpoint.base_url} · {endpoint.wire_api}
      </p>
      {endpoint.last_test ? (
        <ProbeResults result={endpoint.last_test} />
      ) : (
        <p className="flex items-center gap-1.5 text-ink-muted">
          <CircleDashed aria-hidden className="size-4" />
          Not tested yet
        </p>
      )}
    </li>
  );
}

/** Custom OpenAI-compatible endpoints, defined once on this machine (T78). */
export function EndpointsSection() {
  const endpoints = useEndpoints();
  const refresh = useRefreshEndpoints();
  // null: no form; "new": adding; otherwise the name being edited.
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  function done() {
    setEditing(null);
    void refresh();
  }

  async function remove(name: string) {
    setDeleting(null);
    setError(null);
    try {
      await deleteEndpoint(name);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
    await refresh();
  }

  let body;
  if (endpoints.isPending) {
    body = (
      <p className="flex items-center gap-2 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Loading endpoints…
      </p>
    );
  } else if (endpoints.isError) {
    body = (
      <div role="alert" className="flex flex-col items-start gap-2 text-sm">
        <p className="text-danger">
          Couldn't load the endpoints: {endpoints.error.message}
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void endpoints.refetch()}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  } else if (endpoints.data.length === 0 && editing === null) {
    body = (
      <EmptyState
        icon={<CircleDashed aria-hidden />}
        title="No custom endpoints"
        description="Add a local server (llama.cpp, Ollama, vLLM) or a hosted OpenAI-compatible provider."
      />
    );
  } else {
    body = (
      <ul className="flex flex-col divide-y rounded-md border">
        {endpoints.data.map((endpoint) =>
          editing === endpoint.name ? (
            <li key={endpoint.name} className="p-2">
              <EndpointForm endpoint={endpoint} onDone={done} />
            </li>
          ) : (
            <EndpointRow
              key={endpoint.name}
              endpoint={endpoint}
              onEdit={() => {
                setEditing(endpoint.name);
              }}
              onDelete={() => {
                setDeleting(endpoint.name);
              }}
            />
          ),
        )}
      </ul>
    );
  }

  return (
    <section
      aria-labelledby="endpoints-heading"
      className="flex flex-col gap-3"
    >
      <div>
        <h3 id="endpoints-heading" className="text-sm font-medium">
          Custom endpoints
        </h3>
        <p className="text-xs text-ink-muted">
          OpenAI-compatible servers, defined once on this machine. A project
          names an endpoint; its URL and key never go into the project.
        </p>
      </div>
      {body}
      {editing === "new" ? (
        <EndpointForm endpoint={null} onDone={done} />
      ) : null}
      {error ? (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      ) : null}
      {editing === null ? (
        <div>
          <ReasonButton
            variant="outline"
            size="sm"
            reason={endpoints.isSuccess ? null : "Waiting for the daemon"}
            onClick={() => {
              setEditing("new");
            }}
          >
            <Plus aria-hidden />
            Add endpoint
          </ReasonButton>
        </div>
      ) : null}
      <ConfirmDialog
        open={deleting !== null}
        title={`Delete ${deleting ?? ""}?`}
        consequence="The endpoint and its API key in the system keychain will both be removed. Projects that name it will refuse to start."
        action="Delete endpoint"
        destructive
        onConfirm={() => {
          if (deleting !== null) {
            void remove(deleting);
          }
        }}
        onCancel={() => {
          setDeleting(null);
        }}
      />
    </section>
  );
}
