# G vs H: autonomously driven vs human-driven simulation dashboard

- **G** = `/home/atom/project/sim-dashboard` (SpoolHQ run; plan and run records in `~/spoolhq-projects/sim-dashboard/`)
- **H** = `/home/atom/project/sim-results-dashboard` (one developer plus an assistant; its ticket plan is the git-ignored `plan.md`)

Both repositories were left unmodified (`git status` is unchanged in both: G is clean, and H shows only its own pre-existing untracked `Inputs/p100/`). Every experiment used scratch copies of the inputs and scratch SQLite files.

---

## 1 · Verdict

G could not ship in H's place. Its revision comparison rejects every pair that includes rev1 of the supplied data (`backend/app/services/simulations/comparison.py:58`). Its demand "origin finding" is a live pointer that changes when the origin CSV is re-imported (`backend/app/api/routers/demands.py:41`). The UI hides the API's error detail behind "request failed with status 400" (`frontend/src/shared/api/request.ts:7`). The single worst thing: the comparison flow the spec centres on fails on the shipped data, starting with the default selection (rev1 against rev2). The most surprising thing it got right: the import/validation core. It has per-file isolation, SHA-256 change detection, the exact inclusive 0–50 Hz / ≤ 15 mm boundaries, strict header checks, and finite/duplicate/range checks, and it is backed by a suite that passes with 98% line+branch coverage even though its author never once saw it run.

**What the human in the loop bought, concretely:** most of it was bought before any code was written. H's `plan.md` turns the spec into acceptance checks pinned to the real files ("Bracket rev2 is +2.1 mm vs rev1", "re-importing a changed rev1 file does not alter the demand's frozen origin", "rev10 sorts after rev9", "data ending at 40 Hz … never shows a verdict"). Each of those lines matches a defect G shipped. The minute-by-minute review afterwards mostly added behaviour at scale (100 revisions) and UX polish.

---

## 2 · Ground truth

| Check | G | H |
|---|---|---|
| Install | `just install`: exit 0, 0.06 s (lockfiles enforced: `uv sync --locked`, `pnpm --frozen-lockfile`) | `make install` not re-run (deps already present). Note that it is **not** lock-enforcing: `uv sync`, `npm install` (`Makefile:4-5`) |
| Lint | `just lint`: exit 0, 4.4 s. ruff (incl. `S`), ruff format, mypy strict, import-linter (3 contracts kept), line-limit, ESLint, Prettier, tsc | `make lint`: exit 0, 5.5 s. ruff (`E,F,I,B,UP` only, no `S`), ruff format, pyright `standard`, oxlint, tsc, Prettier |
| Backend tests | 39 passed, 0.81 s. **No hang** outside the sandbox (`test_comparisons.py` passes). Coverage 98.04% line+branch, floor 80% | 168 passed, 4.4 s. No coverage tooling in the repo. Measured here with an ephemeral `uv run --with pytest-cov`: **99% line** |
| Frontend tests | Vitest 23 passed, 1.1 s | Vitest 51 passed |
| CI | `.github/workflows/ci.yml` present | none (no `.github/`) |

Both suites emit the same Starlette `httpx` deprecation warning.

**What was and wasn't run.** I ran the backends through their own services and FastAPI `TestClient`, against scratch databases and scratch copies of `Inputs/`: import, results, comparison and demand flows, plus targeted break cases (section 4). I ran H's documented `make import` and `make seed-demands`. I ran G's documented import command, both before and after migrations. **I did not start either frontend in a browser.** The UI findings come from reading the code. Each one says so where it matters.

---

## 3 · Feature parity

Key: ✅ present · ◐ partial · ✗ absent. "G plan" says whether G's ticket plan (`~/spoolhq-projects/sim-dashboard/tickets/`) asked for the thing.

| Capability | G | H | G plan | Notes |
|---|---|---|---|---|
| CSV discovery and import | ✅ CLI | ✅ CLI + API + UI button | T02, T03 | G: `python -m app.services.simulations.sync`; H: `make import`, `POST /api/import`, header dialog |
| Re-import / change detection | ◐ | ✅ | T03 | G skips unchanged and replaces changed files, but deleted files stay served with no report (D-7) |
| Per-file error reporting | ◐ CLI only, exit 0 | ✅ CLI (exit 1/2), API, header badge, report dialog | T03 (CLI only) | UI visibility not planned → planner |
| Stale result after a failed re-import flagged | ✗ | ✅ `frontend/src/revisions/ResultDetail.tsx` alert | not planned | H planned it (`plan.md` T16) |
| Project / revision / component selection | ◐ | ✅ | T01, T08 | G sets project = component = CSV stem, so the component dropdown always has one option. Revisions sort as strings (D-4) |
| Response chart | ◐ | ✅ | T08 | G: hand-rolled SVG, 50 Hz band and peak label; no 15 mm line, no hover, x labels only 0/50/max. H: Recharts band, limit line, peak, tooltip, range control |
| Assessment and stated criterion | ✅ (rounding hazard D-6) | ✅ | T08 | Both state 0–50 Hz inclusive, ≤ 15 mm. H also shows margin and overall peak |
| Revision comparison | ◐ broken for rev1 pairs on supplied data | ✅ multi-revision overlay, baseline, deltas, grid-mismatch note | T05, T09 | D-1 |
| All-components × revisions matrix | ✗ | ✅ `frontend/src/compare/MatrixGrid.tsx` | not planned | Not strictly required by the spec |
| Component history | ✅ | ✅ | T09 | G fetches every revision's full results to build it (section 5) |
| Demand from failed finding | ✅ (API also accepts passing findings, D-12) | ✅ (service rejects passing) | T06, T10 | |
| Manual demand | ✅ | ✅ | T06, T10 | |
| Demand editing | ✅ inline save-on-blur | ✅ drawer | T10 | |
| Demand filtering | ◐ status + project (project ≡ component) | ✅ status, component, text, in the URL | T10 | |
| Demand traceability to origin finding | ◐ origin mutable (D-2); links dead outside current project; no comparison link (D-11) | ✅ frozen origin; "Origin result" and "Compare revs" links | T06, T10 (T10 scope explicitly asks for comparison links) | |
| Latest result per demand | ◐ wrong past rev9 (D-4) | ✅ plus "passes now but still open" flag | T06 | |
| Empty / loading / error states | ◐ errors show only the HTTP status; error state never clears without a re-select | ✅ with retry and recovery polling (`frontend/src/shared/queryClient.ts`) | T08, T09 | |
| Shareable URL state | ✗ | ✅ `frontend/src/shared/useUrlState.ts` | not planned | Not in the spec |
| Starter demands from rev1 | ✗ (manual) | ✅ `make seed-demands` | not planned | The spec gives it as an example |
| Spec deliverable `DECISIONS.md` | ✗ (file is SpoolHQ's one-line index) | ✅ | T11 | D-19 |

---

## 4 · Defects

Severity: **High** = an engineer gets a wrong or unusable answer on the supplied data or a routine action. **Medium** = wrong under plausible conditions. **Low** = minor or cosmetic.

### G

**D-1 · High · Comparison rejects every pair involving rev1 of the supplied data.** `backend/app/services/simulations/comparison.py:58` requires identical frequency sets. rev1 samples 37.6 Hz where rev2/rev3 sample 37.8 Hz (Lens: 36.8 / 44.3).
*Repro:* import `Inputs/`, then `GET /api/revisions/compare` for any project: rev1→rev2 = 400 and rev1→rev3 = 400; rev2→rev3 = 200. The UI defaults to revision = first and compare = second (`frontend/src/pages/home/ui/HomePage.tsx:63`), so the first comparison a user runs fails. The test `backend/tests/test_comparisons.py:118` asserts this behaviour as correct.
*Attribution:* **C.** T05 told the agent to "handle incompatible revision pairs with a clear client error" without defining compatibility or naming the real files. H's plan pins it: "Tests on real data: Bracket rev2 is +2.1 mm vs rev1" (`plan.md` T09) and "differing frequency grids are flagged, never silently resampled" (`plan.md:193`). Contributory B: no gate ever runs the product against the shipped `Inputs/`.

**D-2 · High · A demand's origin finding is not preserved.** The demand stores only `origin_assessment_id` (`backend/app/services/simulations/models.py`, `Demand`). The response rebuilds "origin" from the current assessment (`backend/app/api/routers/demands.py:41-42`), and re-import overwrites assessments in place (`backend/app/services/simulations/sync.py:102`).
*Repro:* create a demand from Bracket rev1 (19.9 mm, FAIL), edit `rev1/Bracket.csv` to lower magnitudes, then re-sync. The demand's origin now reads 1.99 mm, PASS, while its status stays Open.
*Attribution:* **C.** T06's scope says "linked to … triggering finding", which reads naturally as a foreign key, and its done-when items test only *new* revisions. H's plan contains the exact test: "re-importing a changed rev1 file does not alter the demand's frozen origin" (`plan.md:216`), implemented at `backend/tests/api/test_demands.py:268` in H.

**D-3 · High · The UI discards the API's error detail.** `ApiError` sets its message to `request failed with status N` (`frontend/src/shared/api/request.ts:7`), and every error banner renders only that message (`HomePage.tsx:216, 276`; `DemandDashboard.tsx` error banner). Combined with D-1, the engineer sees "Could not compare revisions: request failed with status 400" and never sees "Revisions must have matching response sample frequencies". The spec explicitly asks for "useful feedback".
*Attribution:* **A.** An ordinary client bug that a follow-up ticket closes.

**D-4 · Medium · Revision order is lexicographic, so the "latest result" is wrong past rev9.** `backend/app/api/routers/projects.py:25` orders by name. `backend/app/services/simulations/demands.py:73` orders by insert id, and insert order follows the sorted path names.
*Repro:* inputs `rev1`, `rev2`, `rev10`. The revision list is `['rev1','rev10','rev2']`, and a demand's `latest_result` is **rev2**. H, given the same inputs, gives history `rev1, rev2, rev10` and latest rev10.
*Attribution:* **C.** The spec says new revision folders will appear, and H's plan says "rev10 sorts after rev9" (`plan.md:153`). No G ticket mentions ordering.

**D-5 · Medium · A truncated curve gets a PASS.** `sync.py:86-87` only requires *one* sample ≤ 50 Hz.
*Repro:* `rev2/Housing.csv` holding only `0,1` and `5,2` imports, and the assessment reads PASS, peak 2.0 mm. H rejects it with "data ends at 5 Hz, before the 50 Hz cutoff; cannot be assessed" (`backend/app/services/parsing.py`, end-of-data check).
*Attribution:* **C.** T02 says only "validate … frequency and magnitude constraints". H's plan T16 lists the "data ending at 40 Hz" fixture and "No screen ever shows PASS for data that could not be assessed".

**D-6 · Medium · Display rounding can contradict the verdict.** `format()` uses `toFixed(1)` (`HomePage.tsx:413`; duplicated at `ComparisonView.tsx:77` and `ResponseChart.tsx:154`). A stored peak of 15.04 mm (verified FAIL in the backend) renders as "Peak displacement is 15.0 mm, above the 15 mm limit". By code reading; not rendered in a browser.
*Attribution:* **D (tentative).** H's `frontend/src/shared/format.ts` carries the comment "15.04 must never read as the 15.0 limit", added in the first Revisions-page commit (`901d114`). Git doesn't show whether the person or the assistant raised it; H's session transcript would settle it (section 8). No gate or generic prompt in sight would flag it.

**D-7 · Medium · Deleted source files keep being served with no signal.** `synchronize()` (`sync.py:35`) only visits files that exist.
*Repro:* delete `rev2/Lens.csv` and re-sync. Every file reports `unchanged`, the deletion goes unreported, and rev2 still lists Lens. H marks the file `missing` in the report and the header (`backend/app/services/ingestion.py`, end of `sync_folder`).
*Attribution:* **A.** Not in either plan; H added it during implementation (`952b68a`).

**D-8 · Medium · A failed re-import leaves the old result on screen with no warning.**
*Repro:* after a good import, write `0,abc` into a file and re-sync. The CLI prints `failure`, the old result (15.04 mm) is still served, and nothing in the UI says so. H shows "This result is from the last version that imported cleanly" (`ResultDetail.tsx`, added in `095d66c`).
*Attribution:* **C.** G's plan has no hardening ticket. H's plan T16 is exactly this pass.

**D-9 · Medium · The import command misreports failure.** `main()` (`sync.py:128-135`) always exits 0. With a missing input directory it prints nothing. Run before migrations, it prints nine raw `sqlite3.OperationalError: no such table: source_files` lines and still exits 0 (reproduced on a fresh database).
*Attribution:* **A.**

**D-10 · Medium · The compare dropdown can silently compare a revision with itself.** `HomePage.tsx:63` sets compare = second revision. When the user then selects that revision as the primary one, the controlled `<select>` (`HomePage.tsx:257`) filters out its own value. The browser shows the first remaining option, but state still holds the primary revision, so **Compare** sends from = to. *By code reading; not reproduced in a browser.*
*Attribution:* **A.**

**D-11 · Medium · Demand-table traceability is broken.**
- Demands for any component other than the selected one show "Component 7" (`DemandDashboard.tsx:194-203`).
- Origin and linked-result links are `#revision-N` anchors (`:239, :257`) that exist only in the current project's history table, so they are dead for every other demand.
- There is no link to a comparison, although T10's scope says "Link demand origins to their source result and related revision comparisons".

*Attribution:* **B (reviewer).** The review checks only the done-when list (`runs/T10/004/review.json`: three items, all "met"), so a scope bullet the implementer skipped is never examined. Fix: the reviewer must check every scope bullet, not just done-when.

**D-12 · Low · The API accepts a demand "from a failed finding" that passed.** `create_demand` (`backend/app/services/simulations/demands.py:13`) never checks `assessment.passed`. Only the UI button blocks it.
*Attribution:* **A.**

**D-13 · Low · Foreign keys are not enforced.** `make_engine` (`backend/app/core/db.py:16`) never sets `PRAGMA foreign_keys=ON`, so `ondelete="RESTRICT"/"CASCADE"` on `Demand` and the other models does nothing on SQLite. `backend/tests/test_simulations.py:81` depends on it: it inserts a revision pointing at project 987654.
*Attribution:* **A.**

**D-14 · Low · Charts under-communicate.**
- `ResponseChart.tsx` draws the 50 Hz line but no 15 mm limit line and offers no hover values.
- `ComparisonView.tsx:40-70` has no axes, no legend, and positions x by index. The two curves are told apart by colour alone.

*Attribution:* **A.**

**D-15 · Low · The demand panel unmounts on every revision change.** The revision `onChange` sets `loading` (`HomePage.tsx:185`), and `<DemandDashboard>` sits inside the `!loading` branch (`:322`). The demands are refetched and a half-typed description is lost.
*Attribution:* **A.**

**D-16 · Low · Comparison race.** `loadComparison` (`HomePage.tsx:128`) has no staleness guard. A response that lands after the revision changes is displayed under the new selection.
*Attribution:* **A.**

**D-17 · Low · Template residue.**
- `backend/migrations/versions/0001_create_items.py` still creates an unused `items` table.
- Entity tests live in orphaned template slices: `frontend/src/features/create-item/ui/CreateItemForm.test.tsx` tests `listProjects`, and `frontend/src/widgets/items-panel/ui/ItemsPanel.test.tsx` tests revision results.

*Attribution:* the tests are **B (test-deletion guard).** T07 failed four times on "Deleted test file … ItemsPanel.test.tsx" and T08 three times on "Removed test renders the home page", so the agent repurposed tests in place rather than delete them (`runs/T07/001-004/gates.json`, `runs/T08/001-003/gates.json`). The migration is **A**.

**D-18 · Medium · Project and component are collapsed into one entity.** `sync.py:59-66` creates a Project *and* a Component, both named after the CSV stem. The spec's workflow (select a project, then trace components) degenerates into a redundant one-option component selector, and demands carry a redundant `project_id`.
*Attribution:* **C.** T01 says "projects, components" without saying what maps to what. H made the opposite call (one project, three components; `backend/app/config.py`, `DEFAULT_PROJECT_NAME`) and logged it as a question for a domain expert in its `DECISIONS.md`.

**D-19 · Medium · The spec's `DECISIONS.md` deliverable doesn't exist.** G's `DECISIONS.md` is SpoolHQ's index of one-line entries. The T11 reviewer did flag the absence (`runs/T11/001/review.json`, `changes_requested`). The agent's retry handed the content to "SpoolHQ to write to DECISIONS.md at merge" (`docs/progress/T11.md`), and the merge wrote two index lines (`docs/decisions/general.md`, `ui.md`).
*Attribution:* **B (name collision).** The template reserves the file name the spec asks for, and the merge step overwrites intent.

### H

**H-1 · Medium · Only one project, hard-coded.** `backend/app/config.py` (`DEFAULT_PROJECT_NAME = "Demo Product"`). Folder sync only accepts `rev<number>` folders directly under `Inputs/` (`ingestion.py`, `REVISION_DIR`). Other folders are reported as "skipped" only if they start with "rev"; anything else, such as H's own untracked `Inputs/p100/`, is ignored silently. The project selector cannot show more than one project from folder data. It is documented as an open question.

**H-2 · Low · Rounding can still collide with the limit.** `frontend/src/shared/format.ts` caps at two decimals, so 15.004 mm (FAIL) renders as "15.0 mm". H fixed D-6's case and left a narrower one.

**H-3 · Low · No upper frequency bound.** `parsing.py` warns only when data ends *below* 200 Hz.
*Repro:* a file with a 300 Hz sample imports as PASS; the only warning is about grid mismatch. G rejects it.

**H-4 · Low · No migrations.** `backend/app/db/base.py` `init_db` uses `create_all`, which never alters existing tables, so any schema change silently skips an existing `backend/data/app.db`. Documented under "Left out on purpose".

**H-5 · Low · Cross-site trigger of import.** `POST /api/import` (`backend/app/api/imports.py`) takes no body or credentials, so any web page can fire it as a simple cross-origin POST; CORS only stops the page from reading the reply. Impact is limited to re-syncing the configured folder. *By reading.*

**H-6 · Low · Weaker gates than G.** No `S` security rules, pyright `standard` rather than strict, no coverage floor, no CI.

**H-7 · Low · Installs are not lock-enforced and there are odd runtime dependencies.** `Makefile` uses `npm install` and plain `uv sync`, so `package.json` caret ranges can drift despite the committed lockfiles. The third-party `cn` package (`frontend/src/shared/lib/utils.ts`) stands in for the usual clsx/tailwind-merge helper, and the `shadcn` CLI is a runtime dependency (for one CSS import, `src/index.css:3`).

H is weaker than G on gates, CI and lock discipline (H-6, H-7), and on upper-bound validation (H-3).

---

## 5 · Architecture and quality

**FSD in practice (G).** The lint passes, but placement follows convenience. Everything sits in one page slice: `pages/home/ui/HomePage.tsx` (selection, result view, comparison loading, history, and the `ResultView` / `Metric` sub-components), `DemandDashboard.tsx`, `ComparisonView.tsx` and `ResponseChart.tsx`.

- The demand dashboard is self-contained (it fetches and filters its own data) and should be a `widgets/demand-dashboard` slice.
- Its create and edit actions are `features` (`create-demand`, `edit-demand`).
- The chart belongs in `entities/simulation-result/ui` or `shared/ui`.
- `format()` is copied three times and `message()` twice instead of living in `shared/lib`.
- `widgets/` and `features/` contain only the orphaned template tests (D-17).

This is consistent with handicap 5: each ticket's fresh session re-wrote helpers rather than finding them.

**H** doesn't use FSD (nor was it required to). It uses feature folders (`revisions/`, `compare/`, `demands/`) plus `shared/` and pure fetchers in `api/`, each feature owning a `queries.ts`. The layout is coherent and consistently applied.

**Server state.**
- G hand-rolls `useEffect` + `fetch`, with `active` flags for cleanup on its four load effects (`HomePage.tsx:34-125`).
  - Every page load is a strict waterfall: projects → revisions → results → history.
  - History issues one `GET /revisions/{id}/results` per revision, each carrying *all* samples, and re-runs whenever the revision list changes (`HomePage.tsx:115`).
  - `loadComparison` and the demand list have no guard (D-15, D-16).
- H uses TanStack Query throughout (23 hook call sites; `frontend/src/shared/queries.ts`, `src/revisions/queries.ts`): cached, deduplicated, with keyed invalidation after import (`useRunImport`). Its history commit `c1d6d26` removed a redundant demand-list query.

**Decomposition and size.** No G file is near the 500-line limit, and the `file_size` gate never failed in 43 attempts. **Handicap 3 has no visible effect in the final code**: `prettier --check` in `just lint` rejects hand-compressed JSX, so nothing compressed survived. The density problem in G is conceptual (one page component owning four concerns), not typographic.

**Backend separation.**
- G's routers query the ORM directly (`backend/app/api/routers/projects.py:21-25`, `revisions.py:41-56`); import-linter permits it, but the "thin API" rule is broken in spirit.
- `get_revision_results` issues a `session.get(Component)` plus a samples query per assessment (`revisions.py:48-52`).
- `GET /api/demands` runs one history query per demand (`routers/demands.py:72` → `_read`). Both are N+1.
- H batches demand history in one query (`backend/app/services/queries/demands.py`, `_details`) and pins query counts in `backend/tests/unit/test_query_plans.py`.

**Styling.**
- G uses one global `frontend/src/app/styles.css` with ad-hoc classes (`history-panel demand-panel` reused for unrelated panels).
- H uses Tailwind plus shadcn/Radix primitives in `frontend/src/shared/ui/`.

**Types.** Both hand-mirror the Pydantic schemas in TypeScript (G: `entities/*/model/types.ts`; H: `src/api/*.ts`). Neither generates them from OpenAPI. No drift was found in either.

**Accessibility.**
- G:
  - Its selects are labelled.
  - The history table uses `th scope="row"`.
  - PASS/FAIL is shown as text as well as colour.
  - Charts are `role="img"` with an `aria-label` and no data alternative.
  - The comparison chart distinguishes its two curves by colour only.
- H uses Radix-labelled controls, and its verdict is shown as icon plus word (its `DECISIONS.md` and `plan.md` T12 "greyscale screenshot" check).

---

## 6 · Tests, docs, security

### Tests

G's backend tests genuinely pin these behaviours:
- the inclusive 0 / 50 Hz boundary and exclusion above 50 Hz (`test_simulations.py:231`);
- idempotent re-import (`:178`), changed-file replacement (`:198`), and failure isolation (`:217`);
- every parser rule (`test_discovery.py`);
- comparison identity and deltas (`test_comparisons.py:17`).

Those tests pass against real behaviour.

Weak, vacuous or implementation-bound:
- `test_demands.py:39` "preserves origin" only adds a *new* revision. It can't catch D-2.
- `test_comparisons.py:118` asserts D-1 as intended behaviour. It and every other comparison test uses synthetic matching grids. The frontend mock even uses mismatched grids (`App.test.tsx:38`) with a canned compare response, so no test anywhere crosses the real data.
- `test_simulations.py:81` exercises an impossible state (orphan revision) to cover a branch. It was added in T04 after three test-guard failures on coverage dropping 99.7% → 99.1%.
- `test_simulations.py:29` (`/api/items` returns 404) and `App.test.tsx:168` ("renders the home page": heading only) are template residue kept alive by the deletion guard.
- `test_migrations.py:12` asserts exact column and index name sets: implementation detail.
- `test_demands.py` hard-codes `"origin_revision_id": 1`.

**Honest coverage judgement.** 98% reflects that every line runs, not that behaviour is verified. The tests encode the author's own assumptions, so the gaps sit exactly where the assumptions were wrong. Being able to run the suite (handicap 1) would not have caught D-1, D-2, D-4 or D-5. Only data-anchored acceptance criteria would.

H's tests are anchored to the shipped data: ten backend test files reference the real rev1 values (19.9 mm, 37.6 Hz). Examples: `tests/test_bad_data.py` for broken fixtures, `tests/api/test_demands.py:268` for the frozen origin across re-import, `tests/api/test_projects.py:48` for `sort_key` ordering, and `test_query_plans.py`.

### Docs

| | G `README.md` | H `README.md` + `DECISIONS.md` |
|---|---|---|
| Install / run / import | Accurate. Order matters and is implied, not stated: running the import before `just dev` migrates produces nine raw SQL errors (D-9) | Accurate. `make import`, `make seed-demands` and the missing-folder error were all verified |
| Describes behaviour the code lacks | "Use **Compare revisions** to compare the selected component between two revisions" fails for rev1 pairs (D-1). "Each file reports … failure" is true, but the exit code is always 0 | None found |
| Code behaviour not in docs | Silent persistence of deleted files (D-7) | none found |
| Decisions / domain questions | Short "design notes" section only; spec `DECISIONS.md` missing (D-19) | Full: assumptions, alternatives, expert questions, known limits |

### Security

| Check | G | H |
|---|---|---|
| SQL built from strings | none (SQLAlchemy expressions throughout) | none |
| `shell=True` / shell interpolation | none in `backend/app` | none |
| Path traversal | Discovery uses a fixed configured directory; no request-supplied paths | Image route resolves `Inputs/<name>.png` from the DB name and refuses anything outside the folder (`backend/app/api/components.py:18-27`). Import takes no path from the request |
| Unvalidated fields reaching the DB | Pydantic validates lengths and status; link checks in `create_demand`; FKs unenforced (D-13, Low) | Pydantic plus DB `CHECK` constraints; PATCH rejects extra fields (`api/demands.py`) |
| Secrets | `.env.example` contains only the DB URL | none tracked |
| Manifests | Locked installs enforced | Unlocked installs; `cn`, `shadcn` runtime deps (H-7, Low). `dangerouslySetInnerHTML` in vendored `shared/ui/chart.tsx:92` emits CSS from static config only (informational) |
| Other | none | Cross-site import trigger (H-5, Low) |

### How each one got there

**H's history** (28 commits, unsquashed; feature-sized, no reverts). Its first 21 product commits follow its own `plan.md` T04–T18, including the *planned* hardening tickets: `095d66c` is T16, the bad-data pass, and `4eb77f8` is T17, test completion. So those aren't corrections.

Corrective or post-plan commits, five or six depending on how you count:
- `2dcdaf6`: the error state when the API is unreachable, plus self-recovery. A regression of plan T03's "stopping the backend shows a readable error".
- `c1d6d26`: broken linked-demand links and redundant queries.
- `a713fb3` and `ca8c751`: scaling revisions, compare and demands to growing data, backed by an untracked 100-revision dataset `Inputs/p100/`.
- `060dd3b` and `e10f525`: UX polish and a detail drawer.

Classes: failure-mode UX, broken navigation, behaviour at scale, redundant fetching, layout judgement. In-session minute-level corrections aren't visible in git (section 8).

**G's history** is squashed: one commit per ticket. The run records hold the rounds: 43 attempts for 11 tickets, 32 of them rejected (`runs/T*/0*/gates.json`, summarised here):

| Rejection cause | Attempts | Tickets |
|---|---|---|
| Prettier formatting (handicap 2) | 11 | T08 ×4, T09 ×4, T10 ×3 |
| Coverage ratchet: coverage fell 0.3–9 points below a ~99–100% baseline | 9 | T02 ×3, T03 ×2, T04 ×3, T05 ×1 |
| Frontend test failures (async/flaky assertions) | 9 runs of the test gate | T08 ×2, T09 ×5, T10 ×2 (overlapping with the lint failures) |
| Test-deletion guard on template tests | 7 | T07 ×4, T08 ×3 |
| Reviewer `changes_requested` | 1 | T11 (missing `DECISIONS.md`) |

**Classes in H's corrections with no counterpart in G's loop.** Not one of G's 32 rejections concerned product behaviour: each was formatting, coverage arithmetic, test-guard bookkeeping, a flaky test, or a missing file. No rejection, and no reviewer comment, was about a wrong answer, broken navigation, scale, or failure UX. G shipped an uncaught counterpart for every H class:
- broken navigation (D-11);
- error UX (D-3, plus the sticky error state);
- scale (`HomePage.tsx:115` with N full-payload requests, and D-4);
- redundant fetching (section 5).

---

## 7 · Recommended changes, in priority order

### Fixes to G

1. **Comparison across grids** (`comparison.py:58`). Compare on each revision's own samples, report peak deltas from the stored assessments, and return a `grid_mismatch` flag plus the differing frequencies rather than a 400.
   *Done when* the API returns 200 for all nine supplied pairs and Bracket rev1→rev2 reports +2.1 mm.
2. **Freeze the demand origin.** Add `origin_*` snapshot columns (revision name, metric, value, frequency, limit, range) set at creation, and render the origin from them (`routers/demands.py:41`).
   *Done when* a test that re-imports a changed origin CSV still shows 19.9 mm FAIL.
3. **Surface the API detail.** Parse FastAPI's `detail` in `request.ts` into the `ApiError` message.
   *Done when* the compare and demand error banners show the server's sentence.
4. **Numeric revision ordering.** Store a `sort_key` parsed from the folder name and order `list_revisions` and `demand_results` by it.
   *Done when* a `rev10` fixture test orders rev1, rev2, rev10 and `latest_result` is rev10.
5. **Reject curves that end before 50 Hz** (`sync.py:86`).
   *Done when* a 0–5 Hz fixture is a `failure` naming the cutoff.
6. **Display precision.** Render values with enough digits that a value above 15 can never print as ≤ 15 (or print the stored value verbatim), in one `shared/lib/format.ts`.
   *Done when* a test with 15.04 and 15.004 shows neither as "15.0".
7. **Import hygiene.** Mark deleted sources missing; flag stale results after a failed re-import in the result view; exit non-zero on any failure; fail loudly on a missing directory or an unmigrated database (`sync.py:128`).
   *Done when* tests cover each case and `echo $?` is 1.
8. **Demand table.** Return the component and project names in `DemandRead`; link the origin and linked results to a real view (with query params) and to a comparison.
   *Done when* a test clicks an origin link for a demand outside the current project.
9. **Decide the project/component model** (D-18) and write the spec's `DECISIONS.md` (D-19). Then do the cleanup: `PRAGMA foreign_keys=ON`, the compare-select self-comparison, the limit line on the chart, a legend on the comparison chart, moving `DemandDashboard` into `widgets/`, and deleting the template residue.

### Pipeline changes

1. **Real-data acceptance step.** When the repository ships sample inputs, run a gate that imports them and exercises every read endpoint (all revision pairs for compare). Fail on any 4xx/5xx.
   *Would have caught* D-1 and D-9. *Know it worked* by re-running G's T05 attempt and seeing it rejected.
2. **The reviewer reviews the scope, not only the checklist.** Give the reviewer the ticket's scope bullets, the implementer's report, and the diff. Require a verdict per scope bullet, plus one adversarial pass ("what input makes this give a wrong answer?").
   *Would have caught* D-11's missing comparison links, and plausibly D-2. *Know it worked* by replaying `runs/T10/004` and getting `changes_requested`.
3. **Coverage ratchet with tolerance.** Allow a drop of up to 1 point, or ratchet on changed-lines coverage. Nine attempts were spent recovering 0.3–1 point drops, which produced coverage-only tests (`test_simulations.py:81`).
   *Know it worked* when no rejection cites a sub-1-point drop and no test targets an impossible state.
4. **Test-deletion guard aware of templates.** Auto-allow deleting tests whose subject files the same diff deletes, or mark template tests deletable on the first ticket that replaces them.
   *Would have avoided* seven attempts and the orphaned test slices (D-17).
5. **Tell the agent, in the prompt, to run the formatter**, and add `just fmt`. This is handicap 2, which cost 11 attempts and shaped none of the product's correctness.
6. **Template file-name collision.** Don't reserve spec-level deliverable names (`DECISIONS.md`); move SpoolHQ's index to `docs/decisions/INDEX.md` when the spec names the file.
   *Know it worked* when G's T11 diff contains a real `DECISIONS.md`.
7. **Fix the sandbox hang (handicap 1).** Worth doing, but note the evidence that it didn't cause the backend defects found here (section 6, Tests).
8. **Cross-ticket memory (handicap 5).** Give each session a generated "existing helpers and modules" digest so it reuses `format` / `message` rather than copying them.

### Planning changes

1. **Write acceptance criteria against the shipped data.** The planner must read `Inputs/` and put concrete expected values in done-when, as H's plan did: "rev1 Bracket gives 19.9 mm at 37.6 Hz, FAIL", "Bracket rev2 is +2.1 mm vs rev1", "all nine files parse". This single change maps to D-1, D-4 and D-5. *Know it worked* when generated tickets contain at least one literal value from the inputs.
2. **Turn spec invariants into explicit tests.** Every "must not" or "keep" sentence in the spec gets a done-when test, for example "re-importing the origin revision doesn't change the demand's origin" and "later passing results don't resolve" (D-2).
3. **Add a hardening ticket** after the feature tickets: a bad-data fixture pass (truncated curve, deleted file, failed re-import, missing directory) and a scale pass (≥ 10 revisions, including rev10). This covers D-5, D-7, D-8 and D-4.
4. **Resolve ambiguous domain mappings in the plan.** State how project, component and revision map onto folders and files, and list it as an assumption (D-18).
5. **Cross-check the plan against the spec's deliverables list.** Include an import-status surface in the UI when the spec asks for useful feedback on bad data, and the `DECISIONS.md` content (D-19).

**Needs a human in the seat (D), stated sparingly:**
- (a) Behaviour at scale. H's person built a 100-revision dataset after the plan was done (`Inputs/p100/`, commits `a713fb3`, `ca8c751`). The planning change 3 above would recover part of it, but deciding the defaults (latest revisions first, a show-all toggle) was judgement.
- (b) The display-rounding hazard (D-6), tentatively.

Everything else G missed was either in H's *plan* (so C) or catchable by a gate or reviewer change (so B).

---

## 8 · Unverified

- **Who wrote H's plan, and what the person corrected in-session.** `plan.md` is git-ignored, and its authorship (person vs assistant draft) isn't recorded. I tried to read H's local Claude Code session transcripts (`~/.claude/projects/-home-atom-project-sim-results-dashboard/`) to extract the person's prompts. The tool permission check denied it, so I relied on git and the plan. Allowing that read would settle D-6's attribution and whether H's plan items (frozen origin, natural ordering, real-data checks) came from the person or the assistant. That matters: if the assistant drafted them unprompted, "C" here means *G's planner prompt*, not human judgement.
- **UI-only findings (D-6, D-10, D-14, D-15, D-16, H's UI) were not exercised in a browser.** Confirming them takes running `just dev` and `make dev` and clicking through. I did no hands-on check of H's frontend beyond its passing test suite.
- **The sandbox hang (handicap 1)** didn't reproduce outside the sandbox: the backend suite passed in 0.81 s. Reproducing it needs SpoolHQ's sandbox profile.
- **H-5 (cross-site import trigger)** comes from CORS semantics, not a live cross-origin request.
- **H's install path** (`make install` on a clean clone) wasn't re-run; its dependencies were already present.
- **H's frontend coverage** wasn't measured. G's wasn't either; neither repository collects it.
