import { describe, expect, it } from "vitest";

import { formFrom, isDirty, withAgents } from "./agents-form";

describe("agents form", () => {
  it("leaves untouched settings exactly as they were", () => {
    const base = {
      name: "demo",
      agents: { backends: {}, default: "codex-cli" },
    };
    expect(withAgents(base, formFrom(base))).toEqual(base);
    expect(isDirty(base, formFrom(base))).toBe(false);
    expect(isDirty({ name: "demo" }, formFrom({ name: "demo" }))).toBe(false);
    expect(withAgents({ name: "demo" }, formFrom({ name: "demo" }))).toEqual({
      name: "demo",
    });
  });

  it("drops a backend entry whose fields are emptied", () => {
    const base = {
      agents: {
        backends: { "codex-cli": { model: "m", base_url: "https://x" } },
      },
    };
    const form = formFrom(base);
    form.backends["codex-cli"] = { model: " ", base_url: "" };
    expect(withAgents(base, form)).toEqual({ agents: { backends: {} } });
  });

  it("reads a role as a name or a mapping", () => {
    const form = formFrom({
      agents: {
        planner: "codex-cli",
        reviewer: { backend: "default", model: "m" },
      },
    });
    const none = { effort: "", dropped: "", endpoint: "", custom: false };
    expect(form.roles).toEqual({
      planner: { backend: "codex-cli", model: "", ...none },
      implementer: { backend: "", model: "", ...none },
      reviewer: { backend: "", model: "m", ...none },
    });
  });

  it("writes a plain name when a role's model is emptied", () => {
    const base = { agents: { planner: { backend: "codex-cli", model: "m" } } };
    const form = formFrom(base);
    form.roles.planner.model = "";
    expect(withAgents(base, form)).toEqual({
      agents: { planner: "codex-cli" },
    });
  });

  it("writes a role's endpoint as its name and model only, and keeps a gone one", () => {
    const base = {
      agents: {
        implementer: { backend: "codex-cli", endpoint: "gone", model: "m" },
      },
    };
    const form = formFrom(base);
    expect(form.roles.implementer).toEqual({
      backend: "codex-cli",
      model: "m",
      effort: "",
      dropped: "",
      endpoint: "gone",
      custom: true,
    });
    expect(withAgents(base, form)).toEqual(base);
    form.roles.implementer = {
      ...form.roles.implementer,
      endpoint: "local-llm",
    };
    expect(withAgents(base, form)).toEqual({
      agents: {
        implementer: {
          backend: "codex-cli",
          model: "m",
          endpoint: "local-llm",
        },
      },
    });
  });

  it("drops the endpoint when the role goes back to its backend's login", () => {
    const base = {
      agents: { planner: { backend: "codex-cli", endpoint: "x", model: "m" } },
    };
    const form = formFrom(base);
    form.roles.planner = { ...form.roles.planner, custom: false, model: "" };
    expect(withAgents(base, form)).toEqual({
      agents: { planner: "codex-cli" },
    });
  });
});
