### T72 · The reviewer reviews scope, and code decides the verdict

The reviewer currently checks the checklist and the verdict does not follow from its own items. *Depends on: T12 · 2.5 h*

- The reviewer's input gains the ticket's scope bullets and the implementer's
  structured run note (the `decisions` array and the progress text only, never
  the transcript). The transcript stays withheld, as T12 intended.
- Its response schema gains a verdict per scope bullet — met or not met with a
  reason — alongide the per-Done-when items.
- **The overall verdict is computed by code**, not returned by the model: all
  items and all scope bullets met → approve; any not met → changes_requested;
  the model may still raise `needs_human`, which wins. A response whose flags
  and reasons contradict each other — a `met: true` whose reason states the
  opposite — is treated as an invalid response and retried once, then
  `needs_human`.
- One adversarial question is added to the reviewer prompt: name an input for
  which this change gives a wrong answer, or state that you found none. Its
  answer is recorded on the attempt and shown in the Review panel. It does not
  by itself decide the verdict.
- When the implementer's run note says a gate could not be verified, that
  sentence is put in front of the reviewer and the human: it appears in the
  Review panel and in the drawer's "Why it needs you".

Done when:

- [ ] Replaying the dogfood run's T10 attempt 4 returns `changes_requested`,
      naming the scope bullet about linking demand origins to revision
      comparisons
- [ ] Replaying T11's first review, whose `met: true` contradicted its own
      reason, is treated as invalid and retried
- [ ] A review in which every item is met but the model returns
      `changes_requested` resolves to `approve`, and the discrepancy is logged
- [ ] An implementer note saying the test gate was unverified appears in the
      Review panel and the drawer
- [ ] Lint and tests pass, and CI is green on Linux, macOS and Windows
