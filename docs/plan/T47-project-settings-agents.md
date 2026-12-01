### T47 · Project settings: agents

Pick each role's backend and model from the app. *Depends on: T32, T27 · 2 h*

- A fourth tab in the project panel: **Spec · Tickets · Run · Settings**. Project settings live only in this tab and are stored in that project's `project.yaml` in the workspace, never in the repo.
- In T47 the tab has one section, **Agents**: planner, implementer and reviewer, each with a backend dropdown from the detected backends ("Use default" first), an optional model name, and under **Advanced** a base URL (plain http only for localhost). Plus the default backend.
- Saves through the existing settings route with ETag; a 412 shows the "Changed on disk · Reload · Keep mine" bar; a 422 shows next to its field.
- App Settings (the existing dialog) stays app-wide only. Its gear tooltip reads "App settings", and its Agents tab line reads "Set per project in its Settings tab".
- The panel's invalid-settings bar links to the Settings tab; a project card's menu on Home gets "Project settings".
- The rest of the project settings (commands, merge policy, limits, ClickUp) join this tab in v0.2.

Done when:

- [ ] Changing a role's backend in the tab saves to `project.yaml`, and the next run uses it
- [ ] An invalid base URL is refused next to its field
- [ ] App Settings shows nothing per project

## Progress

## T47 · Project settings: agents

- Plan: T48 · Quality gates for projects added (Phase 3, 2 h, depends on T46: test guard, secret scan, new dependencies to approval, the template's stricter lint); T23 also depends on T48; 47 tickets, 106.5 h; critical path unchanged (44 h).
- Desktop: a fourth project panel tab, **Settings** (`widgets/project-settings`), with one section, Agents: the default backend, and per role (planner, implementer, reviewer) a backend dropdown with "Use default" first, a model and, under Advanced, a base URL; model and base URL belong to the backend, so roles on one backend share them. A backend that isn't installed or logged in is marked (icon + label, its reason in a CSS-only tooltip). Save sends only the changed keys through `PUT …/settings` with If-Match; 412 shows "project.yaml changed on disk · Reload · Keep mine", a 422 lands under its field; leaving the tab with unsaved changes asks first; loading, error and no-backend states. `entities/project` gains `useProjectSettings`/`saveSettings`, `entities/agent` the shared `backendLabel`.
- Links: App Settings' gear reads "App settings" and its Agents tab "Set per project in its Settings tab"; the invalid-settings bar has **Open Settings tab**; a Home card's ⋯ menu has **Project settings** (`?tab=settings`).
- Daemon: a `project.yaml` 422 carries `field`, its first problem's dotted path.
- Tests: daemon (a role's backend and model save changes only those lines, and `Agents.for_project` then picks the new reviewer runner; remote plain http is 422 with its field); Vitest (each role and Use default, a marked backend's reason, Save's If-Match and body, Use default removing the key, 412 Keep mine and Reload, 422 on its field, loading/error/empty, leaving with changes, the tab from `?tab=settings`, the bar link and the card menu, App Settings showing nothing per project).
- Live (`spool serve` with `SPOOLHQ_DEV_FAKE_RUNNER=happy` on its own port, the desktop not driven): the tab's PUT setting the reviewer to `codex-cli` changed `project.yaml` by one line, `reviewer: codex-cli`; `spool agents --project demo` then listed the reviewer on codex-cli; a base URL of `http://example.com` came back 422 with `field` `agents.backends.codex-cli.base_url`. The dev fake runner replaces every role's runner, so the run itself showed `fake`.
- Docs: `agents.md` (In the app: the project's Settings tab), `api.md`; DECISIONS 420–424.
