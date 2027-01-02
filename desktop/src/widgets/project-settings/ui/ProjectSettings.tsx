import { useQueryClient } from "@tanstack/react-query";
import {
  CircleAlert,
  CircleCheck,
  CircleDashed,
  LoaderCircle,
  PencilLine,
  RotateCw,
  TriangleAlert,
} from "lucide-react";
import { useEffect, useState } from "react";

import { BackendSelect, useAgents, type Backend } from "@/entities/agent";
import {
  DeliveryLine,
  deliveryOf,
  PLAN_GONE,
  saveSettings,
  useProject,
  useProjectSettings,
  type SettingsFile,
} from "@/entities/project";
import {
  LIMIT_FIELDS,
  LimitsSection,
  limitsFrom,
  withLimits,
  type LimitsForm,
} from "@/features/limits-settings";
import { PlanPlaceSection } from "@/features/plan-move";
import {
  COMMAND_FIELDS,
  CommandsSection,
  commandsFrom,
  withCommands,
  type CommandsForm,
} from "@/features/project-commands";
import { DeleteProjectSection } from "@/features/project-delete";
import { openSettings } from "@/features/settings";
import {
  UNATTENDED_FIELDS,
  UnattendedSection,
  unattendedFrom,
  withUnattended,
  type UnattendedForm,
} from "@/features/unattended-settings";
import { queryKeys } from "@/shared/api";
import { Button, EmptyState, ReasonButton } from "@/shared/ui";

import {
  conflictOf,
  dropEfforts,
  fieldsOf,
  formFrom,
  problemOf,
  ROLES,
  withAgents,
  type AgentsForm,
  type BackendFields,
  type Problem,
} from "../model/agents-form";
import { BackendDefaults, RoleFields } from "./AgentFields";

interface Props {
  project: string;
  /** Told whenever the form gets or loses unsaved changes. */
  onDirtyChange: (dirty: boolean) => void;
}

function Failure({ text, onRetry }: { text: string; onRetry: () => void }) {
  return (
    <div role="alert" className="flex flex-col items-start gap-2 p-6 text-sm">
      <p className="text-danger">{text}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        <RotateCw aria-hidden />
        Retry
      </Button>
    </div>
  );
}

function Loading({ text }: { text: string }) {
  return (
    <p className="flex items-center gap-2 p-6 text-sm text-ink-muted">
      <LoaderCircle aria-hidden className="size-4 animate-spin" />
      {text}
    </p>
  );
}

/** V2 · Settings tab: the project's own settings, Agents (T47), Commands (T170), Unattended
 * (T80) and Limits (T129), then where its plan is (T160) and deleting it, also when its settings don't load. */
export function ProjectSettings({
  busy,
  ...props
}: Props & {
  /** Why the project can't be deleted now. */
  busy: string | null;
}) {
  return (
    <div className="overflow-auto">
      <Settings {...props} />
      <div className="mx-auto flex max-w-3xl flex-col gap-6 px-6 pb-10">
        <PlanPlaceSection project={props.project} />
        <DeleteProjectSection project={props.project} busy={busy} />
      </div>
    </div>
  );
}

function Settings({ project, onDirtyChange }: Props) {
  const settings = useProjectSettings(project);
  const gone = useProject(project).data?.plan.gone ?? false;
  const agents = useAgents();
  if (settings.isPending) {
    return <Loading text="Loading project.yaml…" />;
  }
  if (settings.isError) {
    return (
      <Failure
        text={
          gone
            ? PLAN_GONE
            : `Couldn't load the settings: ${settings.error.message}`
        }
        onRetry={() => void settings.refetch()}
      />
    );
  }
  if (agents.isPending) {
    return <Loading text="Looking for coding agents…" />;
  }
  if (agents.isError) {
    return (
      <Failure
        text={`Couldn't list the agents: ${agents.error.message}`}
        onRetry={() => void agents.refetch()}
      />
    );
  }
  if (agents.data.backends.length === 0) {
    return (
      <EmptyState
        icon={<CircleDashed aria-hidden />}
        title="No coding agents found"
        description="Install Claude Code or Codex and log in, or add an Anthropic API key, then pick one here."
        action={
          <Button
            onClick={() => {
              openSettings("agents");
            }}
          >
            Open App settings
          </Button>
        }
      />
    );
  }
  return (
    <AgentsSection
      project={project}
      loaded={settings.data}
      backends={agents.data.backends}
      onDirtyChange={onDirtyChange}
    />
  );
}

function AgentsSection({
  project,
  loaded,
  backends,
  onDirtyChange,
}: Props & { loaded: SettingsFile; backends: Backend[] }) {
  const queryClient = useQueryClient();
  const [saved, setSaved] = useState(loaded);
  const [form, setForm] = useState(() => formFrom(loaded.settings));
  const [unattended, setUnattended] = useState(() =>
    unattendedFrom(loaded.settings),
  );
  const [limits, setLimits] = useState(() => limitsFrom(loaded.settings));
  const [commands, setCommands] = useState(() => commandsFrom(loaded.settings));
  const [saving, setSaving] = useState(false);
  const [problem, setProblem] = useState<Problem | null>(null);
  const [conflict, setConflict] = useState<SettingsFile | null>(null);
  // Mine applied onto `base`: the other keys stay as `base` has them.
  const mine = (base: Record<string, unknown>) =>
    withCommands(
      withLimits(withUnattended(withAgents(base, form), unattended), limits),
      commands,
    );
  const dirty =
    JSON.stringify(mine(saved.settings)) !== JSON.stringify(saved.settings);
  const take = (file: SettingsFile) => {
    setSaved(file);
    setForm(formFrom(file.settings));
    setUnattended(unattendedFrom(file.settings));
    setLimits(limitsFrom(file.settings));
    setCommands(commandsFrom(file.settings));
  };

  // Changed outside this form ("Use my default"): shown, unless there are edits here.
  const [seen, setSeen] = useState(loaded);
  if (loaded !== seen) {
    setSeen(loaded);
    if (loaded.etag !== saved.etag && !dirty) {
      take(loaded);
    }
  }

  useEffect(() => {
    onDirtyChange(dirty);
  }, [dirty, onDirtyChange]);
  useEffect(
    () => () => {
      onDirtyChange(false);
    },
    [onDirtyChange],
  );

  const edit = (next: AgentsForm) => {
    setForm(dropEfforts(next, backends));
    setProblem(null); // a new edit tries again
  };
  const editUnattended = (next: UnattendedForm) => {
    setUnattended(next);
    setProblem(null);
  };
  const editLimits = (next: LimitsForm) => {
    setLimits(next);
    setProblem(null);
  };
  const editCommands = (next: CommandsForm) => {
    setCommands(next);
    setProblem(null);
  };
  const editBackend = (name: string, fields: Partial<BackendFields>) => {
    edit({
      ...form,
      backends: {
        ...form.backends,
        [name]: { ...fieldsOf(form, name), ...fields },
      },
    });
  };

  const save = async (base: SettingsFile) => {
    setSaving(true);
    setProblem(null);
    try {
      const next = await saveSettings(project, mine(base.settings), base.etag);
      take(next);
      queryClient.setQueryData(queryKeys.projectSettings(project), next);
      // The project's settings_error and run controls may change.
      void queryClient.invalidateQueries({
        queryKey: queryKeys.project(project),
      });
    } catch (failure) {
      const disk = conflictOf(failure);
      if (disk) {
        setConflict(disk);
      } else {
        setProblem(problemOf(failure));
      }
    } finally {
      setSaving(false);
    }
  };

  const delivery = deliveryOf(saved.settings);
  const errorFor = (field: string) =>
    problem?.field === field ? problem.message : null;
  const shownFields = [
    "agents.default",
    ...ROLES.flatMap((role) => [
      `agents.${role}`,
      `agents.${role}.backend`,
      `agents.${role}.model`,
      `agents.${role}.effort`,
    ]),
    ...[...backends.map((b) => b.name), ...Object.keys(form.backends)].flatMap(
      (name) => [
        `agents.backends.${name}.model`,
        `agents.backends.${name}.base_url`,
      ],
    ),
    ...UNATTENDED_FIELDS,
    ...LIMIT_FIELDS,
    ...COMMAND_FIELDS,
  ];
  const otherProblem =
    problem && !shownFields.includes(problem.field ?? "") ? problem : null;

  return (
    <div className="mx-auto flex max-w-3xl flex-col gap-6 p-6">
      {conflict ? (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm"
        >
          <TriangleAlert aria-hidden className="size-4 shrink-0 text-warning" />
          <span className="flex-1">project.yaml changed on disk</span>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              take(conflict);
              setConflict(null);
              setProblem(null);
              queryClient.setQueryData(
                queryKeys.projectSettings(project),
                conflict,
              );
            }}
          >
            Reload
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              setConflict(null);
              setSaved(conflict);
              void save(conflict);
            }}
          >
            Keep mine
          </Button>
        </div>
      ) : null}
      <div className="flex flex-col gap-1">
        <DeliveryLine {...delivery} />
        {delivery.remote ? (
          <p className="ml-6 text-sm text-ink-muted">
            To stop pushing, remove git.remote from project.yaml.
          </p>
        ) : null}
      </div>
      <CommandsSection
        project={project}
        settings={saved.settings}
        form={commands}
        errorFor={errorFor}
        onChange={editCommands}
      />
      <section
        aria-labelledby="agents-heading"
        className="flex flex-col gap-5 border-t pt-3"
      >
        <div className="flex flex-col gap-1">
          <h2 id="agents-heading" className="text-lg font-semibold">
            Agents
          </h2>
          <p className="text-sm text-ink-muted">
            Which coding agent each role uses in this project. Saved to its
            project.yaml in the workspace, never in the repo.
          </p>
        </div>
        <BackendSelect
          label="Default backend"
          value={form.default}
          backends={backends}
          error={errorFor("agents.default")}
          onChange={(value) => {
            edit({ ...form, default: value });
          }}
        />
        {ROLES.map((role) => (
          <RoleFields
            key={role}
            project={project}
            role={role}
            form={form}
            backends={backends}
            errorFor={errorFor}
            onChange={(fields) => {
              edit({ ...form, roles: { ...form.roles, [role]: fields } });
            }}
          />
        ))}
        <BackendDefaults
          form={form}
          backends={backends}
          errorFor={errorFor}
          onChange={editBackend}
        />
      </section>
      <UnattendedSection
        form={unattended}
        errorFor={errorFor}
        onChange={editUnattended}
      />
      <LimitsSection
        project={project}
        form={limits}
        resolver={unattended.unattended && unattended.resolve_blocks}
        errorFor={errorFor}
        onChange={editLimits}
      />
      <div className="flex flex-col gap-5">
        {otherProblem ? (
          <p
            role="alert"
            className="flex items-center gap-2 text-sm text-danger"
          >
            <CircleAlert aria-hidden className="size-4 shrink-0" />
            Couldn't save: {otherProblem.field ? `${otherProblem.field}: ` : ""}
            {otherProblem.message}
          </p>
        ) : null}
        <div className="flex items-center gap-3">
          <ReasonButton
            reason={
              saving
                ? "Saving…"
                : conflict
                  ? "Reload or keep yours first"
                  : dirty
                    ? null
                    : "No changes to save"
            }
            onClick={() => void save(saved)}
          >
            Save
          </ReasonButton>
          <span className="flex items-center gap-1.5 text-sm text-ink-muted [&_svg]:size-4">
            {dirty ? (
              <>
                <PencilLine aria-hidden />
                Unsaved changes
              </>
            ) : (
              <>
                <CircleCheck aria-hidden className="text-success" />
                Saved
              </>
            )}
          </span>
        </div>
      </div>
      <p className="text-sm text-ink-muted">
        Other project settings come in a later version; for now edit
        project.yaml.
      </p>
    </div>
  );
}
