import type { Schemas } from "@/shared/api";

export type MergePreset = NonNullable<Schemas["CreateProject"]["merge_preset"]>;

/** Where a project's merged tickets go. */
export interface Delivery {
  /** The GitHub URL tickets are pushed to; empty when nothing is pushed. */
  remote: string;
  /** Undefined when the repo wasn't inspected. */
  branch: string | undefined;
  /** Null when the repository's own plan decides. */
  preset: MergePreset | null;
}

// The same URLs as the daemon's `github_repo` (services/git/remote.py).
const REPO =
  "([A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9._-]{0,99}?)";
const GITHUB_URL = new RegExp(
  `^(?:https://github\\.com/${REPO}(?:\\.git)?|git@github\\.com:${REPO}\\.git)$`,
);

/** `owner/repo` of a GitHub HTTPS or SSH URL, or null for anything the daemon refuses. */
export function githubRepo(url: string): string | null {
  const match = GITHUB_URL.exec(url);
  return match?.[1] ?? match?.[2] ?? null;
}

/** What happens to a merged ticket, in the words `spool init` prints too. */
export function deliveryText({ remote, branch, preset }: Delivery): string {
  const into = branch ?? "the checked-out branch";
  if (remote === "") {
    return `Nothing is pushed. Tickets merge into ${into} on this computer.`;
  }
  const where = `${into} on ${githubRepo(remote) ?? "GitHub"}`;
  if (preset === null) {
    return `Tickets are pushed to ${where}, as the plan's merge rules say.`;
  }
  return {
    direct_unless_risky: `Tickets are pushed to ${where}. Risky ones open a pull request.`,
    always_direct: `Tickets are pushed to ${where}, whatever their size or files. Only ones that need your review open a pull request.`,
    always_pr: `Every ticket opens a pull request against ${where}. SpoolHQ's plan, such as acceptance cases, is pushed straight to ${into}.`,
  }[preset];
}

/** The delivery a `project.yaml` describes; a hand-edited merge policy counts as the
 * preset it behaves like. */
export function deliveryOf(settings: Record<string, unknown>): Delivery {
  const { git, merge_policy, default_branch } = settings as {
    git?: { remote?: string | null };
    merge_policy?: {
      max_diff_lines?: number;
      protected_paths?: string[];
      protected_paths_extra?: string[];
    };
    default_branch?: string;
  };
  const extra = merge_policy?.protected_paths_extra ?? [];
  const paths = merge_policy?.protected_paths;
  const everyPath = [...(paths ?? []), ...extra].includes("**");
  const noPath = paths?.length === 0 && extra.length === 0;
  return {
    remote: git?.remote ?? "",
    branch: default_branch ?? "main",
    preset: everyPath
      ? "always_pr"
      : noPath && merge_policy?.max_diff_lines === 100_000
        ? "always_direct"
        : "direct_unless_risky",
  };
}
