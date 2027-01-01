import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CircleX, LoaderCircle, Wrench, X } from "lucide-react";
import { useEffect, useRef, useState, type SyntheticEvent } from "react";
import { flushSync } from "react-dom";

import { DeliveryLine } from "@/entities/project";
import { queryKeys } from "@/shared/api";
import { Button, ConfirmDialog, ReasonButton, showToast } from "@/shared/ui";

import {
  cancelJob,
  cleanupToast,
  fieldError,
  inspectFolder,
  startJob,
  type Folder,
  type Job,
  useJob,
  useProjectsDir,
  useTemplates,
} from "../model/api";
import {
  initialForm,
  missing,
  remoteProblem,
  stayedStep,
  toRequest,
  withTemplate,
  type Form,
  type Start,
} from "../model/form";
import { Checklist } from "./Checklist";
import { Commands, NameAndRepo, SourceSwitch, TemplateCards } from "./Fields";
import { FoundPlan } from "./FoundPlan";
import { ClickUpField, More, RemoteField } from "./More";
import { PlanPlace } from "./PlanPlace";
import { RepoNotices } from "./RepoNotices";
import { SkipCheck } from "./SkipCheck";

/** The element to focus for a request field. */
const FIELD_IDS: Record<string, string> = {
  name: "project-name",
  template: "project-template",
  repo_path: "project-repo",
  "commands.install": "command-install",
  "commands.lint": "command-lint",
  "commands.test": "command-test",
  git_remote: "project-remote",
  merge_preset: "project-preset",
  clickup_list_id: "project-clickup",
  plan: "project-plan-repository",
};
const NO_CANCEL = "It can't be undone any more. This finishes in a moment.";

/** The focus on a request field's control, also when it is in "More" and that is closed. */
function focusField(field: string) {
  const control = document.getElementById(FIELD_IDS[field] ?? "project-name");
  const more = control?.closest("details");
  if (more) {
    more.open = true;
  }
  control?.focus();
  control?.scrollIntoView({ block: "center" }); // with the error below it
}

/**
 * The second step: the form for what the folder is, then the job's checklist. `onBusy`
 * says when closing must ask first; `onCreated` gets the job that made the project.
 */
export function ProjectForm({
  start: from,
  typedName,
  onBack,
  onAgain,
  onClose,
  onBusy,
  onCreated,
}: {
  start: Start;
  /** The name typed before "Back"; empty when there is none. */
  typedName: string;
  onBack: (typedName: string) => void;
  /** The folder of a plan was looked at once more. */
  onAgain: (found: Folder) => void;
  onClose: () => void;
  onBusy: (busy: boolean) => void;
  onCreated: (job: Job) => void;
}) {
  const queryClient = useQueryClient();
  const templates = useTemplates();
  const projectsDir = useProjectsDir();
  const [form, setForm] = useState(() => initialForm(from, typedName));
  const [jobId, setJobId] = useState<string | null>(null);
  const [moreOpen, setMoreOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const { data: job, error: jobError } = useJob(jobId);
  const start = useMutation({
    mutationFn: startJob,
    onSuccess: setJobId,
    onError: (error) => {
      const refused = fieldError(error);
      if (refused) {
        focusField(refused.field);
      }
    },
  });

  const first = templates.data?.[0];
  if (form.source === "template" && form.template === "" && first) {
    setForm(withTemplate(form, first)); // the first template is chosen by default
  }

  const { code, plan } = from;
  const opening = form.source === "plan";
  const stayed = stayedStep(job);
  const failed =
    jobId !== null && (job?.state === "failed" || job?.state === "cancelled");
  const running = start.isPending || (jobId !== null && !stayed && !failed);
  const final = job?.can_cancel === false;
  // Without an answer nobody knows when it finishes, so the way out is open again.
  const noCancel = running && final && !jobError ? NO_CANCEL : null;
  // From here on a cancel only skips the check of the commands.
  const complete = job?.complete === true;
  const stoppable = running && !final && !complete;

  useEffect(() => {
    document.getElementById("project-name")?.focus();
  }, []);

  const progress = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (jobId !== null) {
      progress.current?.focus(); // the form is disabled now
    }
  }, [jobId]);
  const listed = job !== undefined;
  useEffect(() => {
    if (listed) {
      progress.current?.scrollIntoView({ block: "nearest" });
    }
  }, [listed]);

  const next = useRef<HTMLButtonElement>(null);
  const ended = failed || stayed !== undefined;
  useEffect(() => {
    if (ended) {
      next.current?.focus();
    }
  }, [ended]);

  const busy = stoppable || noCancel !== null;
  useEffect(() => {
    onBusy(busy);
  }, [busy, onBusy]);

  // The list shows the project as "Creating…" once step 1 made it, and drops or
  // refreshes it when the job ends.
  const phase = job ? `${job.state}:${String(job.steps[0]?.state)}` : null;
  useEffect(() => {
    if (phase !== null) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
    }
  }, [phase, queryClient]);

  useEffect(() => {
    // A plan that stayed on this machine is said first; then a button opens the project.
    if (job?.state === "succeeded" && !stayed) {
      onCreated(job);
    }
  }, [job, stayed, onCreated]);

  // A name that a folder filled in follows the folder of a new project.
  const named = useRef(from.folder);
  const followFolder = (path: string) => {
    if (code || plan || form.nameTyped || ["", named.current].includes(path)) {
      return;
    }
    named.current = path;
    inspectFolder(path)
      .then(({ name }) => {
        setForm((now) =>
          now.repo.trim() === path && !now.nameTyped ? { ...now, name } : now,
        );
      })
      .catch(() => null); // Create says what is wrong with the folder
  };

  const apiError = start.error ? fieldError(start.error) : null;
  const changeForm = (changed: Form) => {
    const moved = changed.repo !== form.repo;
    const outdated: Record<string, boolean> = {
      name: changed.name !== form.name,
      repo_path: moved,
      git_remote: moved || changed.remote !== form.remote,
    };
    if (apiError && outdated[apiError.field]) {
      start.reset(); // the error was about the old value
    }
    setForm(changed);
  };

  const errorFor = (field: string) =>
    apiError?.field === field
      ? apiError.message
      : field === "git_remote"
        ? remoteProblem(form)
        : null;
  const remoteError = errorFor("git_remote");
  const formError =
    start.error && (apiError === null || !(apiError.field in FIELD_IDS))
      ? (apiError?.message ?? start.error.message)
      : null;

  const reason = missing(form, from);

  const submit = (event: SyntheticEvent) => {
    event.preventDefault();
    if (reason === null && !running && jobId === null) {
      start.mutate(toRequest(form));
    }
  };

  const fix = () => {
    const field = job?.steps.find((step) => step.state === "failed")?.field;
    // Rendered at once, so the field is enabled before it takes focus.
    flushSync(() => {
      setJobId(null);
      start.reset();
    });
    focusField(field ?? "name");
  };

  const close = () => {
    if (stoppable) {
      setConfirming(true);
    } else {
      onClose();
    }
  };

  const stop = () => {
    setConfirming(false);
    if (jobId !== null) {
      void cancelJob(jobId)
        .then((ended) => {
          // The dialog is closed by now; the toast says what the rollback couldn't delete.
          if (ended.complete) {
            showToast(`${ended.project} was already complete, so it stays`);
          }
          if (ended.rollback && ended.rollback.left.length > 0) {
            showToast(cleanupToast(ended), "error");
          }
        })
        .catch(() => null) // a job that already ended has nothing to stop
        .finally(() => {
          void queryClient.invalidateQueries({ queryKey: queryKeys.projects });
        });
    }
    onClose();
  };

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-5">
      <div className="absolute top-4 right-4">
        <ReasonButton
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label="Close"
          reason={noCancel}
          onClick={close}
        >
          <X aria-hidden />
        </ReasonButton>
      </div>
      {running || ended ? null : (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="-mt-3 -mb-2 -ml-2 self-start"
          onClick={() => {
            onBack(form.nameTyped ? form.name : "");
          }}
        >
          <ArrowLeft aria-hidden />
          Back
        </Button>
      )}
      <fieldset
        disabled={jobId !== null}
        className="flex min-w-0 flex-col gap-5"
      >
        {plan ? (
          <FoundPlan
            plan={plan}
            folder={form.repo}
            onAgain={(found) => {
              if (found.plan?.problem === null) {
                focusField("name"); // "Check again" goes away
              }
              onAgain(found);
            }}
          />
        ) : null}
        {code || plan ? null : (
          <SourceSwitch
            form={form}
            setForm={changeForm}
            templates={templates.data}
          />
        )}
        {form.source === "template" ? (
          <TemplateCards
            form={form}
            setForm={setForm}
            templates={templates}
            error={errorFor("template")}
          />
        ) : null}
        <NameAndRepo
          form={form}
          setForm={changeForm}
          onFolder={followFolder}
          projectsDir={projectsDir.data}
          errorFor={errorFor}
        />
        {code ? <RepoNotices found={code} /> : null}
        {plan ? (
          <>
            <RemoteField
              form={form}
              setForm={changeForm}
              errorFor={errorFor}
              origin={plan.origin}
              originBlocked={plan.origin_push_blocked}
            />
            <ClickUpField form={form} setForm={setForm} errorFor={errorFor} />
          </>
        ) : (
          <>
            <Commands
              form={form}
              setForm={setForm}
              job={job}
              errorFor={errorFor}
              detectedFrom={code?.commands.source ?? undefined}
            />
            <PlanPlace
              form={form}
              setForm={setForm}
              branch={code?.branch}
              error={errorFor("plan")}
            />
            <More
              form={form}
              setForm={changeForm}
              open={moreOpen}
              setOpen={setMoreOpen}
              errorFor={errorFor}
              origin={code?.origin}
              originBlocked={code?.origin_push_blocked}
            />
          </>
        )}
      </fieldset>
      {jobId !== null ? (
        <div
          ref={progress}
          tabIndex={-1}
          className="flex flex-col gap-3 text-sm outline-none"
        >
          {job ? <Checklist job={job} form={form} /> : null}
          {running && jobError ? (
            <p role="alert" className="text-danger">
              Can't see how far it is: {jobError.message}
            </p>
          ) : null}
          {stayed ? (
            <div role="alert" className="flex flex-col gap-1">
              <p>The project is ready. Its plan stays on this machine:</p>
              <p className="wrap-anywhere whitespace-pre-line text-warning">
                {stayed.message}
              </p>
              <p>You can move it later in Settings</p>
            </div>
          ) : null}
        </div>
      ) : null}
      {formError ? (
        <p role="alert" className="text-sm text-danger">
          {formError}
        </p>
      ) : null}
      <div className="-mx-6 -mb-6 flex items-center gap-2 border-t px-6 py-3">
        <div className="min-w-0 flex-1">
          {remoteError ? (
            <p className="flex items-start gap-2 text-sm text-danger">
              <CircleX aria-hidden className="mt-0.5 size-4 shrink-0" />
              <span className="min-w-0 wrap-anywhere">{remoteError}</span>
            </p>
          ) : (
            <DeliveryLine
              remote={form.remote.trim()}
              // A template or empty repo starts on main; an existing one on its checked-out branch.
              branch={code?.branch ?? plan?.branch ?? "main"}
              preset={opening ? null : form.preset}
            />
          )}
        </div>
        {stayed ? null : running && complete && !final && jobId !== null ? (
          <SkipCheck job={jobId} />
        ) : (
          <ReasonButton
            type="button"
            variant="outline"
            reason={noCancel}
            onClick={close}
          >
            Cancel
          </ReasonButton>
        )}
        {stayed && job ? (
          <Button
            ref={next}
            type="button"
            onClick={() => {
              onCreated(job);
            }}
          >
            Open project
          </Button>
        ) : failed ? (
          <Button ref={next} type="button" onClick={fix}>
            <Wrench aria-hidden />
            Fix
          </Button>
        ) : running ? (
          <Button type="button" disabled>
            <LoaderCircle aria-hidden className="animate-spin" />
            {opening ? "Opening…" : "Creating…"}
          </Button>
        ) : (
          <ReasonButton type="submit" reason={reason}>
            {opening ? "Open project" : "Create project"}
          </ReasonButton>
        )}
      </div>
      <ConfirmDialog
        open={confirming && stoppable}
        title="Stop and remove what was created?"
        consequence="Creation stops, and the workspace and any folder this job made are deleted. An existing repo is left as it is."
        action="Stop and remove"
        blocked={noCancel}
        destructive
        onConfirm={stop}
        onCancel={() => {
          setConfirming(false);
        }}
      />
    </form>
  );
}
