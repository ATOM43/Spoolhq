import { TriangleAlert } from "lucide-react";

import { backendLabel } from "@/entities/agent";
import { useProject } from "@/entities/project";
import { Button, ReasonButton } from "@/shared/ui";

import {
  DEFAULT_BACKEND,
  useAgentDefaults,
  useApplyDefaults,
  useProjectAgentBlocker,
} from "../model/defaults";
import { openProjectSettings } from "../model/open";
import { SET_UP_FIRST } from "../model/queries";
import { OpenSettingsLink } from "./OpenSettingsLink";

/** The amber bar under a project's header while its agents can't start: why, where to fix
 * it, and **Use my default** when only the model is missing and the user has one. */
export function AgentsProblem({
  project,
  settingsLink = true,
}: {
  project: string;
  /** False on the project's Settings tab, where the fields already are. */
  settingsLink?: boolean;
}) {
  const reason = useProjectAgentBlocker(project);
  const needsModel = useProject(project).data?.needs_model === true;
  const defaults = useAgentDefaults(needsModel).data;
  const apply = useApplyDefaults(project);
  if (reason === null) {
    return null;
  }
  const model = defaults?.default_model;
  return (
    <div
      role="status"
      aria-label="Agents can't start"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 bg-warning/10 px-6 py-2 text-sm"
    >
      <TriangleAlert aria-hidden className="size-4 shrink-0 text-warning" />
      <span className="min-w-0 flex-1 break-words">{reason}</span>
      {needsModel && defaults && model && reason !== SET_UP_FIRST ? (
        <ReasonButton
          variant="outline"
          size="sm"
          reason={apply.isPending ? "Saving…" : null}
          title={`${backendLabel(defaults.default_backend ?? DEFAULT_BACKEND).title} · ${model}`}
          onClick={() => {
            apply.mutate(defaults);
          }}
        >
          Use my default
        </ReasonButton>
      ) : null}
      {reason === SET_UP_FIRST ? (
        <OpenSettingsLink reason={reason} />
      ) : settingsLink ? (
        <Button
          variant="link"
          size="sm"
          className="px-0"
          onClick={openProjectSettings}
        >
          Open this project's agent settings
        </Button>
      ) : null}
      {apply.isError ? (
        <p role="alert" className="w-full text-danger">
          Couldn't save your default: {apply.error.message}
        </p>
      ) : null}
    </div>
  );
}
