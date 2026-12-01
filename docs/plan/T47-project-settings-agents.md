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
