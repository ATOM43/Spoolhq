import { githubRepo, type MergePreset } from "@/entities/project";

import type {
  CreateRequest,
  Folder,
  FoundPlan,
  Inspection,
  Job,
  JobStep,
  Template,
} from "./api";

export type Source = CreateRequest["source"];
export type Place = CreateRequest["plan"];
export type Gate = "install" | "lint" | "test";
export const GATES: readonly Gate[] = ["install", "lint", "test"];

export const NAME_RE = /^[a-z][a-z0-9-]{0,39}$/;
export const NAME_RULE =
  "Use lowercase letters, digits and hyphens, starting with a letter";

/** What a new project can start from. */
export const SOURCES: readonly { value: Source; label: string }[] = [
  { value: "template", label: "Template" },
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

export const PLACES: readonly { value: Place; label: string; help: string }[] =
  [
    {
      value: "repository",
      label: "In the repository (recommended)",
      help: "Teammates see the tickets and the spec. In a public repository everyone can read them.",
    },
    {
      value: "machine",
      label: "Only on this machine",
      help: "Good for a repository that isn't yours. Nobody else sees the tickets.",
    },
  ];

/** What the first step found: where the form starts. */
export interface Start {
  source: Source;
  folder: string;
  name: string;
  /** For `existing`. */
  code?: Inspection | undefined;
  /** For `plan`. */
  plan?: FoundPlan | undefined;
}

export const NEW_PROJECT: Start = { source: "template", folder: "", name: "" };

/** The form for a looked-at folder; null when it leads to none. */
export function startFor(folder: Folder): Start | null {
  const { path, name, code, plan } = folder;
  const start = { folder: path, name };
  switch (folder.kind) {
    case "new":
      return { ...start, source: "template" };
    case "code":
      return code && { ...start, source: "existing", code };
    case "plan":
      return plan && { ...start, source: "plan", plan };
    default:
      return null;
  }
}

export interface Form {
  source: Source;
  template: string;
  name: string;
  /** The user typed the name, so no folder's name replaces it. */
  nameTyped: boolean;
  repo: string;
  commands: Record<Gate, string>;
  remote: string;
  preset: MergePreset;
  plan: Place;
  clickup: string;
}

export const NO_COMMANDS: Record<Gate, string> = {
  install: "",
  lint: "",
  test: "",
};

/** Commands that inspect detected are filled in. The remote never is: a remote is a push
 * target, so it is the user's choice (the origin is offered as a suggestion). */
export function initialForm(
  { source, folder, name, code }: Start,
  typedName = "",
): Form {
  return {
    source,
    template: "",
    name: typedName || name,
    nameTyped: typedName !== "",
    repo: folder,
    commands: {
      install: code?.commands.install ?? "",
      lint: code?.commands.lint ?? "",
      test: code?.commands.test ?? "",
    },
    remote: "",
    preset: "direct_unless_risky",
    clickup: "",
    plan: "repository",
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

/** Why the remote can't be a push target, in the daemon's words, or null. */
export function remoteProblem(form: Form): string | null {
  const remote = form.remote.trim();
  return remote === "" || githubRepo(remote) !== null
    ? null
    : "Use a GitHub URL like https://github.com/o/r";
}

export const DIRTY_REASON = "Commit or stash the repo's changes first";

/** Why Create is disabled, or null. */
export function missing(form: Form, { code, plan }: Start): string | null {
  if (plan && plan.problem !== null) {
    return "This plan can't be opened yet";
  }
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
  if (code && !code.clean) {
    return DIRTY_REASON;
  }
  if (plan) {
    return null; // it brings its commands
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
  if (form.source === "plan") {
    // The plan sets the rest, so the daemon refuses it here, also as the default that the
    // generated type wants.
    return {
      name: form.name,
      source: form.source,
      repo_path: form.repo,
      git_remote: optional(form.remote),
      clickup_list_id: optional(form.clickup),
    } as CreateRequest;
  }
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
    plan: form.plan,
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

/** The step of a plan that couldn't go into the repository, with the reason; the project is
 * there all the same. */
export function stayedStep(job: Job | undefined): JobStep | undefined {
  return job?.state === "succeeded"
    ? job.steps.find((step) => step.name === "plan" && step.state === "skipped")
    : undefined;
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
