### T79 · Codex is the only supported backend

Make one backend the supported one, and stop offering the others. *Depends on: T27, T30 · 2 h*

One tool to keep working, one sandbox and permission model to reason about, and the model swapping the benchmark needs available inside that one adapter. The `AgentRunner` interface and T27's contract suite stay: ship one adapter behind the interface, do not dismantle the interface. It costs nothing now and it is what makes a replacement a new adapter rather than a rewrite — which matters precisely because the tool being standardised on belongs to someone else.

- `spool agents` lists only supported backends as usable. An unsupported one is either absent or shown as unsupported with a reason — never as available. The Claude Code adapter is known broken, and a broken backend shown as available is the same failure as a gate that passes without checking.
- Project settings (T47's Agents tab) offer only supported backends per role. A `project.yaml` naming an unsupported backend fails validation with a message naming the field and the supported set, rather than failing at run time.
- T27's contract suite requires only the supported adapter to pass. The unsupported adapters' cases move to an optional group CI does not gate on, so a broken one cannot block a release and cannot pretend to work either.
- The role-per-backend setting stays, and so does per-role *model* choice: all three roles run on Codex, with a different `model_provider` and `model` each if wanted. That keeps model variety without a second tool.
- Docs: the README and `docs/agents.md` state that Codex is the supported backend for v0.1.0, that others exist behind the same interface but are not supported, and what adding one would involve. A decision entry records the reason.
- Do not delete the other adapters' code in this ticket. Unsupported and absent are different, and deleting is the harder change to reverse.

Done when:

- [ ] `spool agents` never shows an unsupported backend as usable
- [ ] A `project.yaml` naming an unsupported backend is refused with the field and the supported set named
- [ ] CI gates on the Codex adapter's contract cases only; the others run in a group that cannot fail the build
- [ ] The Agents tab offers only supported backends
- [ ] README, `docs/agents.md` and a decision entry state the position
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
