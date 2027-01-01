### T143 · Add feature in the app

After the first plan, features are how a project grows. *Depends on: T141, T142, T164, T165, T166 · 3.5 h*

- Generate plan shows only for a project without a plan. Then the button is **New work**. It opens one dialog, and at the top the user picks the kind, Feature first. A kind is a choice there and never a button of its own. It replaces "Describe it"; Add ticket stays as the form for one ticket by hand. ([design](../design/open-project-and-the-plan-in-the-repository.md))
- It replaces T141's rule that Generate plan is disabled for a description drafted from the code.
- The ticket list can be grouped by feature.

Done when:

- [ ] A new project shows Generate plan and an existing one New work
- [ ] The brief can have screenshots
- [ ] The draft shows what the planner understood
- [ ] No way leads to "Describe it" any more
- [ ] `just lint` and `just test` pass locally, and the work is pushed
