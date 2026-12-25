import { describe, expect, it } from "vitest";

import { toolTarget } from "./target";

describe("toolTarget", () => {
  it("takes the command, file or pattern, else the raw text", () => {
    expect(toolTarget('{"command": "just test"}')).toBe("just test");
    expect(toolTarget('{"file_path": "a.py", "content": "x"}')).toBe("a.py");
    expect(toolTarget('{"pattern": "TODO"}')).toBe("TODO");
    expect(toolTarget('{"command": "cut off')).toBe('{"command": "cut off');
  });
});
