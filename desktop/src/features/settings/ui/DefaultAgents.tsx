import { useState } from "react";

import { BackendSelect, ModelField, type Backend } from "@/entities/agent";
import { ReasonButton } from "@/shared/ui";

import {
  DEFAULT_BACKEND,
  useAgentDefaults,
  useSaveAgentDefaults,
  type AgentDefaults,
} from "../model/defaults";

/** App settings, Agents: the backend and model copied into each new project. */
export function DefaultAgents({ backends }: { backends: Backend[] }) {
  const defaults = useAgentDefaults();
  return (
    <section
      aria-labelledby="default-agents"
      className="flex flex-col gap-3 border-t pt-4"
    >
      <div className="flex flex-col gap-1">
        <h3 id="default-agents" className="text-sm font-semibold">
          Default for new projects
        </h3>
        <p className="text-xs text-ink-muted">
          Copied into a project when it is created. Changing it never changes an
          existing project.
        </p>
      </div>
      {defaults.isError ? (
        <p role="alert" className="text-sm text-danger">
          Couldn't load the default: {defaults.error.message}
        </p>
      ) : defaults.data ? (
        <DefaultForm saved={defaults.data} backends={backends} />
      ) : null}
    </section>
  );
}

function DefaultForm({
  saved,
  backends,
}: {
  saved: AgentDefaults;
  backends: Backend[];
}) {
  const [backend, setBackend] = useState(saved.default_backend ?? "");
  const [model, setModel] = useState(saved.default_model ?? "");
  const save = useSaveAgentDefaults();
  const next: AgentDefaults = {
    default_backend: backend || null,
    default_model: model.trim() || null,
  };
  const same =
    next.default_backend === (saved.default_backend ?? null) &&
    next.default_model === (saved.default_model ?? null);
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!same && !save.isPending) {
          save.mutate(next);
        }
      }}
    >
      <BackendSelect
        label="Default backend"
        value={backend}
        useDefault={DEFAULT_BACKEND}
        backends={backends}
        error={null}
        onChange={(value) => {
          setBackend(value);
          setModel(""); // another backend has other models
        }}
      />
      <ModelField
        key={backend}
        project={null}
        label="Default model"
        backend={backend || DEFAULT_BACKEND}
        value={model}
        fallback=""
        baseUrl=""
        error={save.error?.message ?? null}
        onChange={(value) => {
          setModel(value);
          save.reset();
        }}
      />
      <div>
        <ReasonButton
          type="submit"
          size="sm"
          reason={
            save.isPending ? "Saving…" : same ? "No changes to save" : null
          }
        >
          Save default
        </ReasonButton>
      </div>
    </form>
  );
}
