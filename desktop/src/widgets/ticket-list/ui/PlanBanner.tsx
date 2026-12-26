import { Check, ListChecks, RefreshCw, TriangleAlert } from "lucide-react";
import { useState } from "react";

import {
  problemLabel,
  useApprovePlan,
  useGeneratePlan,
  usePlan,
  type Plan,
} from "@/entities/plan";
import type { Ticket } from "@/entities/ticket";
import { OpenSettingsLink, useProjectAgentBlocker } from "@/features/settings";
import { formatTime, timeAgo } from "@/shared/lib";
import { ConfirmDialog, ReasonButton, showToast } from "@/shared/ui";

import { approvalSummary, hours } from "../model/groups";
import { MissingFileList, MissingFiles } from "./MissingFiles";
import { ReadUiSpec, UiSpecLink } from "./UiSpecView";

const plural = (n: number, word: string) =>
  `${String(n)} ${word}${n === 1 ? "" : "s"}`;

/** A never-blocking warning list: one link per ticket, opening its drawer. */
function WarningList({
  label,
  intro,
  warnings,
  onOpen,
}: {
  label: string;
  intro: string;
  warnings: Plan["warnings"];
  onOpen: (id: string) => void;
}) {
  if (warnings.length === 0) {
    return null;
  }
  return (
    <>
      <p className="mt-2">{intro}</p>
      <ul aria-label={label} className="mt-1 flex flex-col gap-1">
        {warnings.map((warning) => (
          <li key={warning.message}>
            <button
              type="button"
              onClick={() => {
                const first = warning.ticket_ids[0];
                if (first) {
                  onOpen(first);
                }
              }}
              className="text-left text-accent underline"
            >
              {warning.message}
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}

const LANGUAGES: Record<string, string> = {
  python: "Python",
  node: "Node",
  rust: "Rust",
};

/** A new stack's dependencies per language, and what approving means for them. */
function StackDependencies({ stack }: { stack: NonNullable<Plan["stack"]> }) {
  return (
    <>
      <ul aria-label="Dependencies" className="mt-1 flex flex-col gap-1">
        {stack.languages.map((language) => (
          <li key={language} className="break-words">
            {LANGUAGES[language] ?? language}:{" "}
            <span className="font-mono text-xs">
              {stack.dependencies[language]?.join(", ") || "none"}
            </span>
          </li>
        ))}
      </ul>
      <p className="mt-1">
        Approving also approves these dependencies for the setup ticket
        {stack.setup_ticket ? ` ${stack.setup_ticket}` : ""}.
      </p>
    </>
  );
}

/** What approving commits for the UI, before the tickets become Ready. */
function uiCommitText(commit: Plan["ui_commit"]): string {
  if (!commit) {
    return "";
  }
  const images = commit.images.length;
  const spec = commit.spec ? "SpoolHQ commits the UI spec to docs/ui. " : "";
  return images === 0
    ? spec
    : `${spec}${spec ? "It also" : "SpoolHQ"} commits ${plural(images, "screenshot")} from ${commit.folder}. ${images === 1 ? "It becomes" : "They become"} part of the repository. `;
}

/** The draft banner: size, problems and never-blocking warnings as links,
 * Approve plan (D4) and Re-plan. */
export function PlanBanner({
  project,
  plan,
  planning,
  tickets,
  onOpen,
  onOpenUiSpec,
}: {
  project: string;
  plan: Plan;
  /** The planner is drafting tickets again: nothing to approve or start yet. */
  planning: boolean;
  tickets: readonly Ticket[];
  onOpen: (id: string) => void;
  onOpenUiSpec: () => void;
}) {
  const [confirm, setConfirm] = useState<"approve" | "replan" | null>(null);
  const approve = useApprovePlan(project);
  const generate = useGeneratePlan(project);
  const { refetch, isFetching } = usePlan(project);
  const agent = useProjectAgentBlocker(project);
  const problems = plan.problems;
  // Never blocking: criteria with no concrete value (T69), no interface (T83), or
  // items written before each said how it is checked.
  const unanchored = plan.warnings.filter(
    (w) => w.code === "unanchored_criteria",
  );
  const unvalidated = plan.warnings.filter(
    (w) => w.code === "unvalidated_checks",
  );
  const undeclared = plan.warnings.filter(
    (w) => w.code === "undeclared_interface",
  );
  const shell = plan.warnings.filter(
    (w) => w.code === "ui_shell" && w.ticket_ids.length > 0,
  );
  const deletions = plan.warnings.filter(
    (w) => w.code === "unmatched_deletions",
  );
  const unrunnable = plan.warnings.filter(
    (w) => w.code === "unrunnable_command",
  );
  // About the whole plan, so there is no ticket to open.
  const wholePlan = plan.warnings.filter(
    (w) =>
      [
        "ui_spec",
        "uncovered_screens",
        "ui_shell",
        "ui_spec_edited",
        "small_tickets",
      ].includes(w.code) && w.ticket_ids.length === 0,
  );
  const count = plural(plan.ticket_count, "ticket");
  const summary = approvalSummary(tickets);
  const stack = plan.stack;
  const applies = !stack
    ? ""
    : stack.template === null
      ? "SpoolHQ sets the commands in project.yaml. "
      : `SpoolHQ puts the ${stack.template} template into the repository as one commit and sets the commands in project.yaml. `;

  return (
    <section
      aria-label="Draft plan"
      className={
        problems.length > 0
          ? "flex flex-wrap items-start gap-3 rounded-lg border border-warning/40 bg-warning/10 p-4"
          : "flex flex-wrap items-start gap-3 rounded-lg border border-accent/30 bg-accent/10 p-4"
      }
    >
      {problems.length > 0 ? (
        <TriangleAlert aria-hidden className="mt-0.5 size-5 text-warning" />
      ) : (
        <ListChecks aria-hidden className="mt-0.5 size-5 text-accent" />
      )}
      <div className="min-w-0 flex-1 text-sm">
        <p className="font-semibold">
          Draft plan · {count} · {hours(plan.total_h)}
          {plan.generated_at ? (
            <span title={formatTime(plan.generated_at)}>
              {" "}
              · generated {timeAgo(plan.generated_at)}
            </span>
          ) : null}
        </p>
        <MissingFiles
          files={plan.missing_inputs}
          checking={isFetching}
          onCheck={() => {
            void refetch().then(({ data, error }) => {
              if (error) {
                showToast(
                  `Couldn't check the files: ${error.message}`,
                  "error",
                );
              } else if (data?.missing_inputs.length === 0) {
                showToast("Every file the tickets read is there");
              }
            });
          }}
          onOpen={onOpen}
        />
        {stack ? (
          <div className="my-2">
            <p className="font-semibold">
              {stack.template === null
                ? "New stack"
                : `Stack: ${stack.template}`}
            </p>
            {stack.summary ? (
              <p className="text-ink-muted">{stack.summary}</p>
            ) : null}
            <p className="break-words">{stack.reason}</p>
            {stack.template === null ? (
              <StackDependencies stack={stack} />
            ) : null}
            <p className="text-ink-muted">
              {stack.template === null
                ? "Approving the plan sets the commands; the setup ticket then builds the project. "
                : "Approving the plan puts it into the repository and sets the commands. "}
              To use another stack, name it in the spec and re-plan.
            </p>
          </div>
        ) : null}
        {problems.length > 0 ? (
          <>
            <p>
              {plural(problems.length, "problem")} to fix before you can
              approve:
            </p>
            <ul className="mt-1 flex flex-col gap-1">
              {problems.map((problem) => (
                <li key={`${problem.code}:${problem.message}`}>
                  <button
                    type="button"
                    disabled={problem.ticket_ids.length === 0}
                    onClick={() => {
                      const first = problem.ticket_ids[0];
                      if (first) {
                        onOpen(first);
                      }
                    }}
                    className="text-left text-accent underline disabled:text-ink disabled:no-underline"
                  >
                    {problemLabel(problem)}
                  </button>{" "}
                  <UiSpecLink text={problem.message} onOpen={onOpenUiSpec} />
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="text-ink-muted">
            No problems. Review the tickets, then approve to make them Ready.
          </p>
        )}
        <WarningList
          label="Unanchored criteria"
          intro={`${plural(unanchored.length, "ticket")} with no concrete expected value in Done when. You can still approve; add values while you review:`}
          warnings={unanchored}
          onOpen={onOpen}
        />
        <WarningList
          label="Undeclared interfaces"
          intro={`${plural(undeclared.length, "ticket")} with no declared interface. You can still approve; name each route or command under Interface, or write that it has none:`}
          warnings={undeclared}
          onOpen={onOpen}
        />
        <WarningList
          label="Unvalidated checks"
          intro="Some Done when items were written before each item said how it is checked. They are treated as checked by the diff and were not validated; re-plan to bring them onto the new format:"
          warnings={unvalidated}
          onOpen={onOpen}
        />
        <WarningList
          label="App shell"
          intro="One ticket builds the app shell, and a new one comes before the screens. You can still approve; fix ui_shell or depends_on in the ticket files:"
          warnings={shell}
          onOpen={onOpen}
        />
        <WarningList
          label="Unmatched deletions"
          intro={`${plural(deletions.length, "ticket")} may delete files that weren't there when the plan was made. You can still approve; correct the paths, unless an earlier ticket creates the files:`}
          warnings={deletions}
          onOpen={onOpen}
        />
        <WarningList
          label="Commands nobody runs"
          intro="Some Done when items name a command that isn't one of the project's. You can still approve; say what a test or the diff can show instead:"
          warnings={unrunnable}
          onOpen={onOpen}
        />
        {wholePlan.map((warning) => (
          <p key={warning.message} className="mt-2 break-words">
            {warning.message}{" "}
            <UiSpecLink text={warning.message} onOpen={onOpenUiSpec} />
          </p>
        ))}
      </div>
      <div className="flex flex-wrap items-start gap-2">
        <ReadUiSpec project={project} onOpenUiSpec={onOpenUiSpec} />
        <ReasonButton
          variant="outline"
          reason={
            planning
              ? "Planner is running"
              : generate.isPending
                ? "Starting the planner…"
                : agent
          }
          onClick={() => {
            setConfirm("replan");
          }}
        >
          <RefreshCw aria-hidden />
          Re-plan
        </ReasonButton>
        <ReasonButton
          reason={
            planning
              ? "Planner is running"
              : problems.length > 0
                ? `Fix ${plural(problems.length, "problem")} first`
                : approve.isPending
                  ? "Approving…"
                  : null
          }
          onClick={() => {
            setConfirm("approve");
          }}
        >
          <Check aria-hidden />
          Approve plan
        </ReasonButton>
      </div>
      <OpenSettingsLink reason={agent} project={project} />
      <ConfirmDialog
        open={confirm === "approve"}
        title={`Approve ${count}?`}
        consequence={`${uiCommitText(plan.ui_commit)}${applies}The tickets become Ready. Nothing runs until you press Run next or Run all, and you can still edit a Ready ticket before it starts.`}
        action={`Approve ${count}`}
        onCancel={() => {
          setConfirm(null);
        }}
        onConfirm={() => {
          setConfirm(null);
          approve.mutate(undefined, {
            onError: (error) => {
              showToast(`Couldn't approve the plan: ${error.message}`, "error");
            },
          });
        }}
      >
        {plan.missing_inputs.length > 0 ? (
          <div className="mt-4 text-sm">
            <p className="font-semibold">
              Tickets that need these files won't start until you commit them:
            </p>
            <MissingFileList files={plan.missing_inputs} />
          </div>
        ) : null}
        <dl className="mt-4 grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 rounded-md border bg-surface-sunken p-3 text-sm">
          {stack ? (
            <>
              <dt className="text-ink-muted">Stack</dt>
              <dd className="min-w-0 break-words">
                {stack.template ?? (
                  <>
                    <p>New stack</p>
                    <p>{stack.summary}</p>
                    <p>{stack.reason}</p>
                    <StackDependencies stack={stack} />
                  </>
                )}
              </dd>
            </>
          ) : null}
          <dt className="text-ink-muted">Tickets</dt>
          <dd>
            {plan.ticket_count} in {plural(summary.phases, "phase")}
          </dd>
          <dt className="text-ink-muted">Estimate</dt>
          <dd>{hours(plan.total_h)}</dd>
          <dt className="text-ink-muted">Review required</dt>
          <dd className="flex flex-wrap items-center gap-1">
            {plural(summary.review.length, "ticket")}
            {summary.review.map((ticket) => (
              <span key={ticket.id} className="font-mono text-xs">
                {ticket.id}
              </span>
            ))}
          </dd>
          {summary.firstUp ? (
            <>
              <dt className="text-ink-muted">First up</dt>
              <dd className="flex items-center gap-2">
                <span className="font-mono text-xs">{summary.firstUp.id}</span>
                {summary.firstUp.meta.title}
              </dd>
            </>
          ) : null}
        </dl>
      </ConfirmDialog>
      <ConfirmDialog
        open={confirm === "replan"}
        title="Re-plan from the spec?"
        consequence="The planner drafts tickets again. Draft tickets you haven't edited are replaced; edited and approved tickets are kept."
        action="Re-plan"
        onCancel={() => {
          setConfirm(null);
        }}
        onConfirm={() => {
          setConfirm(null);
          generate.mutate(undefined, {
            onError: (error) => {
              showToast(
                `Couldn't start the planner: ${error.message}`,
                "error",
              );
            },
          });
        }}
      />
    </section>
  );
}
