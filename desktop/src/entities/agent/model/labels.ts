import type { Agents } from "./queries";

export type Backend = Agents["backends"][number];

interface Label {
  title: string;
  login: string;
  /** Every way to log in, when there is more than one. */
  ways?: string[];
}

const LABELS: Record<string, Label> = {
  "claude-code-cli": {
    title: "Claude Code",
    login: "run `claude auth login` in a terminal",
    ways: [
      "Run `claude auth login` in a terminal",
      "Start SpoolHQ with CLAUDE_CODE_OAUTH_TOKEN set (`claude setup-token` makes one)",
      "Start SpoolHQ with ANTHROPIC_API_KEY set (billed per use)",
    ],
  },
  "codex-cli": { title: "Codex", login: "run `codex login` in a terminal" },
  "claude-agent-sdk": {
    title: "Claude Agent SDK",
    login: "add an Anthropic API key in Accounts",
  },
};

/** A backend's display name and how to log in to it. */
export function backendLabel(name: string): Label {
  return LABELS[name] ?? { title: name, login: "log in to it in a terminal" };
}
