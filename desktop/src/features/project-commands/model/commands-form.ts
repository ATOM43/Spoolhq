export const GATES = ["install", "lint", "test"] as const;
export type Gate = (typeof GATES)[number];

/** The Commands section's form: each command as typed, empty for none. */
export type CommandsForm = Record<Gate, string>;

type Data = Record<string, unknown>;

/** The 422 fields the section shows next to its inputs. */
export const COMMAND_FIELDS = GATES.map((gate) => `commands.${gate}`);

const textOf = (value: unknown) => (typeof value === "string" ? value : "");
const commandsOf = (settings: Data) => (settings.commands ?? {}) as Data;

export function commandsFrom(settings: Data): CommandsForm {
  const commands = commandsOf(settings);
  return {
    install: textOf(commands.install),
    lint: textOf(commands.lint),
    test: textOf(commands.test),
  };
}

/** `base` with the commands that changed; an emptied one goes. */
export function withCommands(base: Data, form: CommandsForm): Data {
  const before = commandsFrom(base);
  const changed = GATES.filter((gate) => form[gate].trim() !== before[gate]);
  if (changed.length === 0) {
    return base;
  }
  const kept = Object.entries(commandsOf(base)).filter(
    ([name]) => !changed.some((gate) => gate === name),
  );
  const typed = changed
    .map((gate) => [gate, form[gate].trim()])
    .filter(([, command]) => command !== "");
  return { ...base, commands: Object.fromEntries([...kept, ...typed]) };
}

/** The commands that are only changed in project.yaml, with their values. */
export function otherCommands(settings: Data): [string, string][] {
  return Object.entries(commandsOf(settings))
    .filter(([name]) => !GATES.some((gate) => gate === name))
    .map(([name, value]): [string, string] => [name, textOf(value)])
    .filter(([, value]) => value !== "");
}
