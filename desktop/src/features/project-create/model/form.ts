import { githubRepo, type MergePreset } from "@/entities/project";

import type { CreateRequest, Inspection, Job, JobStep, Template } from "./api";

/** `plan` comes with Open project (T163). */
export type Source = Exclude<CreateRequest["source"], "plan">;
export type Gate = "install" | "lint" | "test";
export const GATES: readonly Gate[] = ["install", "lint", "test"];

export const NAME_RE = /^[a-z][a-z0-9-]{0,39}$/;
export const NAME_RULE =
  "Use lowercase letters, digits and hyphens, starting with a letter";

export const SOURCES: readonly { value: Source; label: string }[] = [
  { value: "template", label: "Template" },
  { value: "existing", label: "Existing repo" },
  { value: "empty", label: "Empty repo" },
];

export const PRESETS: readonly {
  value: MergePreset;
  label: string;
  help: string;
}[] = [
  {
    value: "direct_unless_risky",
    label: "Direct unless risky",
    help: "Merges on its own; large diffs and protected paths wait for you.",
  },
  {
    value: "always_pr",
    label: "Always pull request",
    help: "Every ticket waits for you, as a pull request when there is a remote.",
  },
  {
    value: "always_direct",
    label: "Always direct",
    help: "Merges without asking, unless the reviewer says it needs a person.",
  },
];

export interface Form {
  source: Source;
  template: string;
  name: string;
  repo: string;
  commands: Record<Gate, string>;
  remote: string;
  /** Push to origin filled `remote` in; false once it is typed. */
  remoteFromOrigin: boolean;
  preset: MergePreset;
  clickup: string;
}

export const NO_COMMANDS: Record<Gate, string> = {
  install: "",
  lint: "",
  test: "",
};

export function initialForm(): Form {
  return {
    source: "template",
    template: "",
    name: "",
    repo: "",
    commands: NO_COMMANDS,
    remote: "",
    remoteFromOrigin: false,
    preset: "direct_unless_risky",
    clickup: "",
  };
}

/** The form with `template` chosen and its commands filled in. */
export function withTemplate(form: Form, template: Template): Form {
  return {
    ...form,
    template: template.name,
    commands: { ...template.commands },
  };
}

/** The form with each command inspect detected; undetected commands keep what they had.
 * The remote is never filled in: a remote is a push target, so it is the user's choice
 * (the origin is offered as a suggestion). */
export function withInspection(form: Form, found: Inspection): Form {
  const commands = { ...form.commands };
  for (const gate of GATES) {
    const command = found.commands[gate];
    if (command) {
      commands[gate] = command;
    }
  }
  return { ...form, commands };
}

/** `next`, without the previous repo's origin when the repo or source changed. */
export function withoutOldOrigin(form: Form, next: Form): Form {
  const moved = next.source !== form.source || next.repo !== form.repo;
  return moved && next.remoteFromOrigin
    ? { ...next, remote: "", remoteFromOrigin: false }
    : next;
}

/** Why the remote can't be a push target, in the daemon's words, or null. */
export function remoteProblem(form: Form): string | null {
  const remote = form.remote.trim();
  return remote === "" || githubRepo(remote) !== null
    ? null
    : "Use a GitHub URL like https://github.com/o/r";
}

export const DIRTY_REASON = "Commit or stash the repo's changes first";

/** Why Create is disabled, or null; `dirty` when inspect found uncommitted changes. */
export function missing(form: Form, dirty = false): string | null {
  if (form.name === "") {
    return "Enter a project name";
  }
  if (!NAME_RE.test(form.name)) {
    return NAME_RULE;
  }
  if (form.source === "template" && form.template === "") {
    return "Choose a template";
  }
  if (form.repo.trim() === "") {
    return "Choose the repo folder";
  }
  if (form.source === "existing" && dirty) {
    return DIRTY_REASON;
  }
  if (
    form.source !== "empty" &&
    GATES.some((gate) => form.commands[gate].trim() === "")
  ) {
    return "Set the install, lint and test commands";
  }
  return null;
}

const optional = (text: string) => (text.trim() === "" ? null : text.trim());

export function toRequest(form: Form): CreateRequest {
  return {
    name: form.name,
    source: form.source,
    repo_path: form.repo.trim(),
    template: form.source === "template" ? form.template : null,
    commands: {
      install: optional(form.commands.install),
      lint: optional(form.commands.lint),
      test: optional(form.commands.test),
    },
    git_remote: optional(form.remote),
    merge_preset: form.preset,
    clickup_list_id: optional(form.clickup),
    // The form doesn't ask yet (T163), so nothing is committed or pushed unsaid.
    plan: "machine",
  };
}

/** A step's title for this job: the repo step says what it does for the source. */
export function stepTitle(
  step: JobStep,
  form: Form | undefined,
  job: Job,
): string {
  if (step.name === "repo") {
    return job.source === "template"
      ? `Generate from ${form?.template ?? "the template"}`
      : job.source === "existing"
        ? "Prepare repo"
        : "Init repo";
  }
  if (
    step.name === "commands" &&
    step.state !== "pending" &&
    step.state !== "skipped"
  ) {
    const passed = String(step.passed.length);
    if (!form) {
      return `${step.title} · ${passed} passed`; // the panel has no form to count
    }
    const total = GATES.filter(
      (gate) => form.commands[gate].trim() !== "",
    ).length;
    return `${step.title} · ${passed} of ${String(total)} passed`;
  }
  return step.title;
}

/** Each command's state while the commands step runs or after it, for its field. */
export function gateState(
  job: Job | undefined,
  form: Form,
  gate: Gate,
): "passed" | "running" | "failed" | null {
  const step = job?.steps.find((s) => s.name === "commands");
  if (!step) {
    return null;
  }
  if (step.passed.includes(gate)) {
    return "passed";
  }
  if (step.state === "failed" && step.field === `commands.${gate}`) {
    return "failed";
  }
  const next = GATES.find(
    (g) => form.commands[g].trim() !== "" && !step.passed.includes(g),
  );
  return step.state === "running" && next === gate ? "running" : null;
}
