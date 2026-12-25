const TARGET_KEYS = [
  "command",
  "file_path",
  "notebook_path",
  "path",
  "pattern",
];

/** What a tool call works on: its command, file or pattern, from the input JSON (cut
 * at 2,000 characters by the daemon, so it may not parse; then the raw text). */
export function toolTarget(inputSummary: string): string {
  try {
    const input: unknown = JSON.parse(inputSummary);
    if (typeof input === "string") {
      return input; // Codex's command is a plain string
    }
    if (input !== null && typeof input === "object") {
      const fields = input as Record<string, unknown>;
      const key = TARGET_KEYS.find((name) => typeof fields[name] === "string");
      if (key !== undefined) {
        return fields[key] as string;
      }
    }
  } catch {
    // shown as the raw text below
  }
  return inputSummary.slice(0, 200);
}
