import { describe, expect, it } from "vitest";

import { commandsFrom, otherCommands, withCommands } from "./commands-form";

const BASE = {
  name: "demo",
  commands: { test: "just test", smoke: "just smoke", lock: null },
};

describe("the commands in the settings", () => {
  it("changes nothing while nothing is typed", () => {
    expect(withCommands(BASE, commandsFrom(BASE))).toBe(BASE);
    expect(withCommands({}, commandsFrom({}))).toEqual({});
  });

  it("sets what changed, and an emptied one goes", () => {
    const form = { install: " just install ", lint: "", test: " " };
    expect(withCommands(BASE, form)).toEqual({
      name: "demo",
      commands: { smoke: "just smoke", lock: null, install: "just install" },
    });
  });

  it("lists the others that are set", () => {
    expect(otherCommands(BASE)).toEqual([["smoke", "just smoke"]]);
  });
});
