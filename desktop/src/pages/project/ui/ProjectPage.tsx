import { LoaderCircle, RotateCw } from "lucide-react";
import { useCallback, useState } from "react";
import { Navigate, useParams, useSearchParams } from "react-router";

import { useDaemonStatus } from "@/features/daemon-status";
import { deleteBlocker } from "@/features/project-delete";
import {
  useProject,
  useProjectEvents,
  useSpec,
  FINISH_MOVE_FIRST,
  type ProjectDetail,
} from "@/entities/project";
import { isPlanning, usePlan } from "@/entities/plan";
import { isRunLive, useCurrentRun, useDropRunEvents } from "@/entities/run";
import { NewWorkDialog } from "@/features/new-work";
import { StayedLine } from "@/features/plan-move";
import { FailingCommands } from "@/features/project-commands";
import { AgentsProblem, useProjectSettingsRequests } from "@/features/settings";
import { DaemonError } from "@/shared/api";
import {
  Button,
  ConfirmDialog,
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/shared/ui";
import { DaemonStatusPanel } from "@/widgets/daemon-down-panel";
import { ProjectSettings } from "@/widgets/project-settings";
import { SpecTab, type SpecPart } from "@/widgets/spec-editor";
import { NewTicketDrawer, TicketDrawer } from "@/widgets/ticket-drawer";
import { TicketList } from "@/widgets/ticket-list";

import { BARS_ID, useNewWork } from "../model/new-work";
import {
  fixFirst,
  formatUsage,
  guidance,
  panelState,
  type Tab,
} from "../model/state";
import { ConfirmCommands } from "./ConfirmCommands";
import { CreatingPanel } from "./CreatingPanel";
import { InterruptedMove } from "./InterruptedMove";
import { ProjectHeader } from "./ProjectHeader";
import { RunControls } from "./RunControls";
import { RunTab } from "./RunTab";
import { SettingsBar } from "./SettingsBar";
import { TagsProblem } from "./TagsProblem";

/** V2 · Project panel: header with run controls, tabs Spec · Tickets · Run · Settings. */
export function ProjectPage() {
  const { id = "" } = useParams();
  const { status, checking, retry } = useDaemonStatus();

  return (
    <div className="flex h-full min-h-0 flex-col">
      {status.state === "ok" ? (
        // Mounted only while the daemon answers, so its queries refetch when it is back.
        <Panel name={id} />
      ) : (
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-4 px-6 py-16">
          <DaemonStatusPanel
            status={status}
            onRetry={retry}
            checking={checking}
          />
        </div>
      )}
    </div>
  );
}

function Panel({ name }: { name: string }) {
  const project = useProject(name);
  // The creation job holding the project; kept after it ends, to show how it ended.
  const [creating, setCreating] = useState<string | null>(null);
  const [created, setCreated] = useState(false);
  const { refetch } = project;
  const onCreated = useCallback(() => {
    void refetch().then(() => {
      setCreated(true);
      setCreating(null);
    });
  }, [refetch]);
  const data = project.data;
  if (data?.run_state === "creating" && data.job_id && creating === null) {
    setCreating(data.job_id);
  }
  if (creating !== null && data) {
    return (
      <CreatingPanel project={data} job={creating} onCreated={onCreated} />
    );
  }
  if (project.isPending) {
    return (
      <p className="flex items-center gap-2 px-6 py-6 text-sm text-ink-muted">
        <LoaderCircle aria-hidden className="size-4 animate-spin" />
        Loading {name}…
      </p>
    );
  }
  if (project.isError) {
    const missing =
      project.error instanceof DaemonError &&
      project.error.detail.kind === "api" &&
      project.error.detail.status === 404;
    return missing ? (
      <Navigate to="/" replace /> // deleted, here or in another window
    ) : (
      <div
        role="alert"
        className="flex flex-col items-start gap-2 px-6 py-6 text-sm"
      >
        <p className="text-danger">
          Couldn't load {name}: {project.error.message}
        </p>
        <Button
          variant="outline"
          size="sm"
          onClick={() => void project.refetch()}
        >
          <RotateCw aria-hidden />
          Retry
        </Button>
      </div>
    );
  }
  return (
    <Loaded
      project={project.data}
      initialTab={created ? "spec" : null}
      reloading={project.isFetching}
      onReload={() => void project.refetch()}
    />
  );
}

const TAB_LIST =
  "h-auto w-full justify-start gap-6 rounded-none border-b bg-transparent px-6 py-0";
const TAB =
  "h-10 flex-none rounded-none border-0 border-b-2 border-transparent px-0 data-[state=active]:border-accent data-[state=active]:bg-transparent data-[state=active]:shadow-none";
const focusBars = () => document.getElementById(BARS_ID)?.focus();
const TABS: readonly Tab[] = ["spec", "tickets", "run", "settings"];
/** `?ticket=new`: the drawer on a ticket that isn't saved yet. */
const NEW_TICKET = "new";

function Loaded({
  project,
  initialTab,
  reloading,
  onReload,
}: {
  project: ProjectDetail;
  initialTab: Tab | null;
  reloading: boolean;
  onReload: () => void;
}) {
  const current = useCurrentRun(project.name);
  const spec = useSpec(project.name);
  // The project's REST answer came first, so its latest_seq is where the stream starts.
  useProjectEvents([project]);
  const [params, setParams] = useSearchParams();
  const asked = TABS.find((tab) => tab === params.get("tab")) ?? null;
  const ticket = params.get("ticket");
  // The drawer lives in the URL (?ticket=T04), so a reload restores it.
  const openTicket = useCallback(
    (id: string | null) => {
      setParams((previous) => {
        const next = new URLSearchParams(previous);
        if (id === null) {
          next.delete("ticket");
        } else {
          next.set("ticket", id);
        }
        return next;
      });
    },
    [setParams],
  );
  const closeTicket = useCallback(() => {
    openTicket(null);
  }, [openTicket]);
  // A replay lives in the URL too (?run=7&attempt=2), so a reload reopens it.
  const positive = (key: string) => {
    const value = Number(params.get(key));
    return Number.isInteger(value) && value > 0 ? value : null;
  };
  const replayRun = positive("run");
  const replayAttempt = positive("attempt");
  const showReplay = useCallback(
    (replay: { runId: number; attempt: number | null } | null) => {
      setParams((previous) => {
        const next = new URLSearchParams(previous);
        next.delete("run");
        next.delete("attempt");
        if (replay !== null) {
          next.set("run", String(replay.runId));
          if (replay.attempt !== null) {
            next.set("attempt", String(replay.attempt));
          }
        }
        return next;
      });
    },
    [setParams],
  );
  useDropRunEvents(project.name);
  const [chosen, setChosen] = useState<Tab | null>(asked ?? initialTab);
  const [specPart, setSpecPart] = useState<SpecPart>("task");
  // Leaving the Settings tab with unsaved changes asks first.
  const [settingsDirty, setSettingsDirty] = useState(false);
  const [leaving, setLeaving] = useState<Tab | null>(null);
  const goTo = (tab: Tab) => {
    if (chosen === "settings" && tab !== "settings" && settingsDirty) {
      setLeaving(tab);
    } else {
      setChosen(tab);
    }
  };

  useProjectSettingsRequests(
    useCallback(() => {
      setChosen("settings");
    }, []),
  );

  const work = useNewWork(project, (tab) => {
    if (tab === "spec") {
      setSpecPart("task");
    }
    goTo(tab);
  });
  const plan = usePlan(project.name);
  const ready = !current.isPending && !spec.isPending && !plan.isPending;
  const state = panelState(project, current.data, isPlanning(plan.data));
  if (ready && chosen === null) {
    setChosen(state.tab); // opening lands on the state's tab (section 8), once
  }
  const live = isRunLive(current.data);

  return (
    <>
      <div className="flex flex-col gap-2 px-6 pt-4 pb-2">
        <ProjectHeader project={project} />
        <div className="flex flex-wrap items-start justify-between gap-4">
          <p className="pt-2 text-sm text-ink-muted">
            {guidance(project, state)}
          </p>
          <RunControls
            project={project.name}
            state={state}
            usage={formatUsage(current.data)}
            offline={
              project.plan.open_move
                ? FINISH_MOVE_FIRST
                : project.settings_error
                  ? fixFirst(project)
                  : current.isError
                    ? `Couldn't read the run: ${current.error.message}`
                    : null
            }
          />
        </div>
      </div>
      <StayedLine
        project={project.name}
        plan={project.plan}
        onGone={focusBars}
      />
      <div
        id={BARS_ID}
        tabIndex={-1}
        className="outline-none focus:ring-2 focus:ring-accent/50 focus:ring-inset"
      >
        <InterruptedMove project={project.name} to={project.plan.open_move} />
        <ConfirmCommands
          project={project.name}
          confirmation={project.confirmation ?? null}
        />
      </div>
      <SettingsBar
        project={project}
        reloading={reloading}
        onReload={onReload}
        onOpenSettings={() => {
          goTo("settings");
        }}
      />
      <AgentsProblem
        project={project.name}
        settingsLink={chosen !== "settings"}
      />
      {chosen === "settings" ? null : (
        <FailingCommands
          project={project.name}
          onOpenSettings={() => {
            goTo("settings");
          }}
        />
      )}
      <TagsProblem problem={project.tags_problem ?? null} />
      <ConfirmDialog
        open={leaving !== null}
        title="Leave without saving?"
        consequence="Your changes to the settings are not saved and will be lost."
        action="Discard changes"
        destructive
        onCancel={() => {
          setLeaving(null);
        }}
        onConfirm={() => {
          setSettingsDirty(false);
          setChosen(leaving);
          setLeaving(null);
        }}
      />
      <Tabs
        value={chosen ?? "spec"}
        onValueChange={(value) => {
          goTo(value as Tab);
        }}
        className="min-h-0 flex-1 gap-0"
      >
        <TabsList className={TAB_LIST}>
          <TabsTrigger value="spec" className={TAB}>
            Spec
          </TabsTrigger>
          <TabsTrigger value="tickets" className={TAB}>
            Tickets <span className="text-ink-muted">{project.total}</span>
          </TabsTrigger>
          <TabsTrigger value="run" className={TAB}>
            Run
            {live ? (
              <span className="size-2 rounded-full bg-accent">
                <span className="sr-only"> (live)</span>
              </span>
            ) : null}
          </TabsTrigger>
          <TabsTrigger value="settings" className={TAB}>
            Settings
          </TabsTrigger>
        </TabsList>
        <div className="relative flex min-h-0 flex-1 flex-col">
          {/* Kept mounted, so switching tabs never drops an edit that isn't saved yet. */}
          <TabsContent
            value="spec"
            forceMount
            className="flex min-h-0 flex-col data-[state=inactive]:hidden"
          >
            <SpecTab
              project={project}
              active={chosen === "spec"}
              part={specPart}
              onPart={setSpecPart}
              onViewPlan={() => {
                setChosen("tickets");
              }}
              onNewWork={work.onNewWork}
              blockerFor={work.blockerFor}
              onBlockers={work.onSpecBlockers}
            />
          </TabsContent>
          <TabsContent value="tickets" className="overflow-auto p-6">
            <TicketList
              project={project}
              onOpen={openTicket}
              onAdd={() => {
                openTicket(NEW_TICKET);
              }}
              onNewWork={work.onNewWork}
              onOpenBrief={work.onOpenBrief}
              blockerFor={work.blockerFor}
              onOpenSpec={() => {
                setSpecPart("task");
                setChosen("spec");
              }}
              onOpenUiSpec={() => {
                setSpecPart("ui");
                setChosen("spec");
              }}
            />
          </TabsContent>
          <TabsContent value="run" className="flex min-h-0 flex-col">
            <RunTab
              project={project.name}
              current={current}
              state={state}
              replay={
                replayRun === null
                  ? null
                  : { runId: replayRun, attempt: replayAttempt }
              }
              onReplay={showReplay}
              onOpenTicket={openTicket}
              onShowTickets={() => {
                setChosen("tickets");
              }}
            />
          </TabsContent>
          <TabsContent value="settings" className="flex min-h-0 flex-col">
            <ProjectSettings
              project={project.name}
              onDirtyChange={setSettingsDirty}
              busy={deleteBlocker({
                running: live,
                planning: isPlanning(plan.data),
              })}
            />
          </TabsContent>
          {ticket === NEW_TICKET ? (
            <NewTicketDrawer
              project={project.name}
              onSaved={openTicket}
              onClose={closeTicket}
            />
          ) : ticket ? (
            <TicketDrawer
              project={project.name}
              ticketId={ticket}
              onOpen={openTicket}
              onOpenBrief={work.onOpenBrief}
              onClose={closeTicket}
              onShowRun={(attempt) => {
                showReplay(attempt ?? null);
                setChosen("run");
              }}
            />
          ) : null}
        </div>
      </Tabs>
      <NewWorkDialog
        project={project.name}
        open={work.open}
        blockerFor={work.blockerFor}
        everything={work.everything}
        onClose={work.onClose}
        onNew={work.onNewWork}
        onDone={() => {
          work.onClose();
          goTo("tickets");
        }}
      />
    </>
  );
}
