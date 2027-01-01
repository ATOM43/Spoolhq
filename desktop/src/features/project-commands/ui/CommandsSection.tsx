import { CircleCheck, CircleX, LoaderCircle } from "lucide-react";
import { useId } from "react";

import { useProject, useProjectBlocker } from "@/entities/project";
import { useCurrentRun } from "@/entities/run";
import { Button, describedBy, Field, Input, ReasonButton } from "@/shared/ui";

import {
  useCommandsCheck,
  useStartCommandsCheck,
  useStopCommandsCheck,
  type CheckedCommand,
  type CommandsCheck,
} from "../model/check";
import {
  GATES,
  otherCommands,
  type CommandsForm,
  type Gate,
} from "../model/commands-form";
import { CheckOutput } from "./CheckOutput";

const ACTIVE = "A run is using them. Change them when it is finished.";

const LABEL: Record<Gate, string> = {
  install: "Install",
  lint: "Lint",
  test: "Test",
};
const RESULT: Record<CheckedCommand["status"], string> = {
  passed: "Passed on the last commit",
  failed: "Failed on the last commit",
  timed_out: "Timed out on the last commit",
  error: "Couldn't start",
};

/** V2 · Settings tab: install, lint and test, each with **Check**, and the other commands to
 * read. Saving is the form's. */
export function CommandsSection({
  project,
  settings,
  form,
  errorFor,
  onChange,
}: {
  project: string;
  /** As they are saved. */
  settings: Record<string, unknown>;
  form: CommandsForm;
  errorFor: (field: string) => string | null;
  onChange: (form: CommandsForm) => void;
}) {
  const id = useId();
  const active = useCurrentRun(project).data?.active === true;
  const blocker = useProjectBlocker(project);
  const waiting = useProject(project).data?.waiting_commands ?? null;
  const check = useCommandsCheck(project);
  const start = useStartCommandsCheck(project);
  const stop = useStopCommandsCheck(project);
  const running = check.data?.state === "running";
  const other = otherCommands(settings);
  const problem =
    start.error?.message ??
    stop.error?.message ??
    check.error?.message ??
    (check.data?.state === "failed" ? check.data.message : null);

  /** Another text is the user's own command, which waits for no ticket. */
  const waitsFor = (name: string, command: string) =>
    waiting?.commands.includes(name) && command.trim() === `just ${name}`
      ? `${waiting.ticket} sets this up`
      : null;
  const reasonFor = (gate: Gate) =>
    form[gate].trim() === ""
      ? "Set the command first"
      : (waitsFor(gate, form[gate]) ??
        blocker ??
        (active ? "Wait until the run is finished" : null) ??
        (running || start.isPending ? "A check is running" : null));
  const run = (gate: Gate) => {
    // Lint and test need what install puts into the copy.
    const install = form.install.trim();
    start.mutate({
      ...(install === "" ? {} : { install }),
      [gate]: form[gate].trim(),
    });
  };

  return (
    <section aria-labelledby="commands-heading" className="flex flex-col gap-5">
      <div className="flex flex-col gap-1">
        <h2 id="commands-heading" className="text-lg font-semibold">
          Commands
        </h2>
        <p className="text-sm text-ink-muted">
          Gates run these on every ticket. Check runs one on your last commit,
          in a temporary copy, after the install command.
        </p>
        {active ? (
          <p id={`${id}-active`} className="text-sm text-warning">
            {ACTIVE}
          </p>
        ) : null}
      </div>
      {GATES.map((gate) => {
        const fieldId = `${id}-${gate}`;
        const error = errorFor(`commands.${gate}`);
        return (
          <div key={gate} className="flex flex-col gap-1.5">
            <Field id={fieldId} label={LABEL[gate]} error={error}>
              <div className="flex gap-2">
                <Input
                  id={fieldId}
                  value={form[gate]}
                  placeholder="Not set"
                  className="font-mono"
                  spellCheck={false}
                  autoComplete="off"
                  readOnly={active}
                  aria-invalid={error !== null}
                  aria-describedby={
                    active ? `${id}-active` : describedBy(fieldId)
                  }
                  onChange={(event) => {
                    onChange({ ...form, [gate]: event.target.value });
                  }}
                />
                <ReasonButton
                  variant="outline"
                  aria-label={`Check ${gate}`}
                  reason={reasonFor(gate)}
                  onClick={() => {
                    run(gate);
                  }}
                >
                  Check
                </ReasonButton>
              </div>
            </Field>
            {waitsFor(gate, form[gate]) ? (
              <p className="text-sm text-ink-muted">
                {waitsFor(gate, form[gate])}
              </p>
            ) : null}
            <Result check={check.data} gate={gate} command={form[gate]} />
          </div>
        );
      })}
      {running ? (
        <Button
          variant="outline"
          size="sm"
          className="self-start"
          disabled={stop.isPending}
          onClick={() => {
            stop.mutate();
          }}
        >
          {stop.isPending ? "Stopping the check…" : "Stop the check"}
        </Button>
      ) : null}
      {problem ? (
        <p role="alert" className="text-sm wrap-anywhere text-danger">
          Couldn't check it: {problem}
        </p>
      ) : null}
      {other.length > 0 ? (
        <div className="flex flex-col gap-1 text-sm">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            {other.map(([name, command]) => (
              <div key={name} className="contents">
                <dt className="text-ink-muted">{name}</dt>
                <dd className="min-w-0 font-mono wrap-anywhere">
                  {command}
                  {waitsFor(name, command) ? (
                    <span className="block font-sans text-ink-muted">
                      {waitsFor(name, command)}
                    </span>
                  ) : null}
                </dd>
              </div>
            ))}
          </dl>
          <p className="text-ink-muted">Change it in project.yaml</p>
        </div>
      ) : null}
    </section>
  );
}

/** What the latest check says about the command in the field, if it is the one checked. */
function Result({
  check,
  gate,
  command,
}: {
  check: CommandsCheck | null | undefined;
  gate: Gate;
  command: string;
}) {
  if (!check || check.commands[gate] !== command.trim()) {
    return null;
  }
  const result = check.results?.find((one) => one.gate === gate);
  if (!result) {
    return check.state === "running" ? (
      <p
        role="status"
        className="flex items-center gap-1.5 text-sm text-accent"
      >
        <LoaderCircle aria-hidden className="size-4 motion-safe:animate-spin" />
        Checking…
      </p>
    ) : (
      <p className="text-sm text-ink-muted">
        {check.state === "done"
          ? "Not checked: the install command didn't pass"
          : "Not checked"}
      </p>
    );
  }
  const passed = result.status === "passed";
  return (
    <div className="flex flex-col gap-1">
      <p
        role="status"
        className={
          passed
            ? "flex items-center gap-1.5 text-sm text-success"
            : "flex items-center gap-1.5 text-sm text-danger"
        }
      >
        {passed ? (
          <CircleCheck aria-hidden className="size-4" />
        ) : (
          <CircleX aria-hidden className="size-4" />
        )}
        {RESULT[result.status]}
      </p>
      <CheckOutput of={gate} output={result.output} />
    </div>
  );
}
