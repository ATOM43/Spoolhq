# GitHub delivery

A project with `git.remote` in `project.yaml` delivers approved tickets to GitHub. Without it, nothing changes: tickets merge into the local default branch as in [integration](integration.md).

The code is in three parts. The git mechanics are `services/git/remote.py` (fetch, compare, push, push a tag, delete a remote branch, parse `owner/repo`) and `services/git/own.py` ([SpoolHQ's own commits](#spoolhqs-own-commits), and the fetch both share). The GitHub REST API is `services/github/` (the client with the token, headers, timeouts, rate limits and redaction; pull requests and their reviews; the token lookup), which imports no other service. The orchestration is `services/runloop/`: `delivery.py` (`Delivery`, on top of T14's `LocalIntegrator` in `integration.py`, which also holds crash recovery), `pr_body.py` (the pull request's text) and `polling.py` (`GitHubPoller`).

## Which mode

```python
delivery_mode(decision, has_remote) -> "direct" | "pr" | "approval"
```

The [merge policy](merge-policy.md) decides on the final squash diff: when no rule holds (`review_required`, `diff_size`, `protected_paths`, the reviewer's `needs_human`), the ticket is pushed directly to the default branch; when any holds, it goes through a pull request. `run.integration: hold` still holds every ticket locally first ([local approval](merge-policy.md#local-approval)).

## Git authentication

Fetches and pushes are plain `git fetch` and `git push` through SpoolHQ's git runner, so they use your own setup exactly as a manual `git push` would: your credential helper for an HTTPS remote, your SSH agent for an SSH one. SpoolHQ never writes credentials into git config, URLs or command lines. Hooks stay disabled and git never prompts (`GIT_TERMINAL_PROMPT=0`); a remote that needs a password you haven't stored fails with git's error. ssh runs with `GIT_SSH_COMMAND=ssh -o BatchMode=yes`, so a passphrase-protected key without an agent fails at once with ssh's error instead of waiting for the 300 s timeout. If you set `GIT_SSH_COMMAND`, `GIT_SSH` or `core.sshCommand` yourself, yours is used and the daemon logs one warning that a passphrase prompt could hang until the timeout.

`git.remote` must be a `github.com` URL (`https://github.com/<owner>/<repo>` or `git@github.com:<owner>/<repo>.git`); SpoolHQ reads `owner/repo` from it. It doesn't need a matching `git remote` in your repository: SpoolHQ fetches by URL and stores what it fetched as `refs/spoolhq/remote/<branch>`, so your remotes and remote-tracking branches (`origin/main`) don't change.

## The GitHub token

The GitHub API (opening pull requests and polling them) needs a token; git itself doesn't. SpoolHQ looks for it in this order:

1. `SPOOLHQ_GITHUB_TOKEN` in the daemon's environment.
2. The OS keychain, through [keyring](https://pypi.org/project/keyring/): service `spoolhq`, key `github` (macOS Keychain, Windows Credential Locker, the Secret Service on Linux).

```sh
spool secrets set github     # asks for the token without echoing it; never from the command line
```

The token goes only into the `Authorization` header of API requests. It is never logged (the daemon log redacts it, as it does the daemon's own token), never written to the workspace, the run files or git config, never put in a URL or on a command line, and every API error message has it replaced with `[redacted]`. Direct mode works without a token; PR mode without one blocks the ticket before anything is pushed (after the squash, once the policy has chosen PR mode):

```text
PR mode needs a GitHub token; run spool secrets set github or set SPOOLHQ_GITHUB_TOKEN
```

A fine-grained token needs read and write access to the repository's **Pull requests** (and read access to its metadata). API calls use `Accept: application/vnd.github+json`, `X-GitHub-Api-Version: 2022-11-28` and 30-second timeouts.

## Fetch first

Before integrating, SpoolHQ fetches the remote's default branch and compares it with local `main`:

| Local `main` | What happens |
| --- | --- |
| The same as the remote's | Integration goes on. |
| Behind it | Local `main` is fast-forwarded to it first, with T14's rule: a dirty main checkout (or a rebase or merge in progress) **waits**, and nothing is touched. |
| Has commits the remote doesn't (ahead or diverged) | The ticket is **blocked**, nothing is pushed. |

```text
local main has commits that are not on https://github.com/acme/demo; push or reset them first:
  3f2a9c1 my own work
If they are SpoolHQ's own, push them once with git push
```

The last line is for a project whose `main` got ahead before T156, when SpoolHQ didn't push [its own commits](#spoolhqs-own-commits).

The same fetch brings the remote's [ticket tags](#tags).

SpoolHQ never pushes your own unpushed commits: the squash commit's parent is always a commit the remote already has, and this is checked again just before the push.

### Choosing a push target

Nothing is pushed unless you set `git.remote`. The Open project dialog leaves the GitHub remote empty for every source; for a repo with a GitHub origin, with or without a plan, it says `This repo's origin is <owner>/<repo>.` with a **Push to origin** button. `spool init` takes a remote only from `--remote`. The dialog (next to Create), `spool init` (after creating) and the project's Settings tab all say what happens to a merged ticket:

| Remote and preset | Line |
| --- | --- |
| no remote | `Nothing is pushed. Tickets merge into main on this computer.` |
| `direct_unless_risky` | `Tickets are pushed to main on acme/demo. Risky ones open a pull request.` |
| `always_direct` | `Tickets are pushed to main on acme/demo, whatever their size or files. Only ones that need your review open a pull request.` |
| `always_pr` | `Every ticket opens a pull request against main on acme/demo. SpoolHQ's plan, such as acceptance cases, is pushed straight to main.` |

A new project (a template or an empty repository) with a remote pushes its first commit when it is created, so its first ticket can be delivered. The GitHub repository must exist and have no commits; SpoolHQ looks before it creates anything and never forces the push. An existing repository is not pushed at its creation, except for the one commit that [adds the plan](project-yaml.md#a-plan-in-the-repository-two-files).

SpoolHQ never changes a saved `git.remote`. To stop pushing, remove it from `project.yaml`.

### A push URL that points elsewhere blocks pushing

Every fetch and push names the URL in `git.remote` on the command line, never a remote by name, and git applies `remote.<name>.pushurl` only to a push by name. So SpoolHQ checks it itself. When your repository has a remote for the same `owner/repo` as `git.remote` (HTTPS and SSH forms match, upper and lower case too) and that remote has push URLs, none of which is that repository, SpoolHQ won't push there. That covers `git remote set-url --push origin DISABLED`, an empty value, another repository and anything that isn't a GitHub URL. One such remote is enough.

```text
This repo blocks pushing to acme/demo: remote "origin" has a different push URL. Leave the GitHub remote empty, or change that push URL.
```

Creating a project with such a remote is refused. A guard added later blocks the ticket before anything is fetched, merged or pushed, and it is checked again right before every push, tag push and branch deletion. There is no setting to override it: change the push URL or remove `git.remote`. SpoolHQ never pushes to the push URL instead. If git can't read the config, that is an error, not "no guard".

`url.<base>.insteadOf` and `pushInsteadOf` are git's own rewrites and apply to a push by URL as usual; the guard compares the values as written, before any rewrite.

**Limit:** an SSH host alias (`git@github-work:acme/demo.git`) isn't recognised as GitHub. As a remote's `url` it gives no guard; as its `pushurl` it counts as pointing elsewhere, so the remote is guarded.

## SpoolHQ's own commits

SpoolHQ also commits its plan to the default branch, outside any ticket's work. With `git.remote` each of these commits is on GitHub before anything after it counts as done, so the next ticket finds local `main` equal to the remote's:

| Commit | When | How |
| --- | --- | --- |
| A ticket's acceptance cases | After an approval, or before the ticket's first run | Written straight to the branch |
| The UI spec's files | Approving a plan | Written straight to the branch |
| A reference image added, replaced or removed in the Spec tab | At once | Written straight to the branch |
| New reference images in the folder | Approving a plan | Committed in the checkout |
| A chosen template's files | Approving a plan | Committed in the checkout |
| A plan [in the repository](project-yaml.md#changing-the-plan): an approval, an edited ticket, the spec, shared settings | At once | Written straight to the branch |

Each starts with the push guard and the [fetch](#fetch-first) of a delivery (`catch_up`): local `main` behind the remote is fast-forwarded, and with commits that the remote lacks nothing is committed. Whose a commit is never matters, and its message and author aren't looked at: only the commit just made is pushed, and only when its parent is a commit the remote has.

- **Written straight to the branch:** the commit is built in a temporary worktree and pushed, and only then do local `main` and the checkout move. When the push fails, nothing has changed on this machine. When only the last step fails, because the checkout got dirty meanwhile or SpoolHQ was stopped, the next fetch catches up and nothing is committed twice.
- **Committed in the checkout:** when the push fails, the commit is taken back, the files are as they were before, and the message says that nothing changed. If a step after a template's push fails, this machine is put back, the message says `couldn't put back main on GitHub`, and approving again uses the files that are there.
- **The remote moved meanwhile:** all of it starts again with a new fetch, at most 3 times. Then `main moved 3 times while SpoolHQ was committing …; try again`.
- **No permission, a hook:** git's error, as for a ticket. A ticket whose cases can't be pushed is blocked, as when they can't be committed. Unpushed commits of yours are found before an agent writes the cases.
- **No network:** a run [pauses](run-loop.md#network-outage) and tries again, with the cases it has. Anything you do by hand, such as an approval, shows git's error.

**Always pull request** is about tickets. These commits go straight to `main` in every preset, because a ticket's worktree starts from them.

**Limit: a protected `main`.** GitHub refuses these commits then, also with Always pull request. There is no second attempt:

```text
main is protected on GitHub, and SpoolHQ has to commit T01's acceptance cases there. Allow your account to push to main, or remove the GitHub remote
```

**Limit: SpoolHQ killed between a commit in the checkout and its push.** Local `main` is then ahead by that commit, and the message above names it: push it once with `git push`.

## Direct mode: push before advancing

1. Merge main into the worktree, rerun the gates if that brought anything, and build the squash commit on top of `main` (now equal to the remote's) — all as in [integration](integration.md#the-steps). **Journal: `committed`.**
2. `git push <remote> <commit>:refs/heads/<default_branch>`: a plain push, never `--force`. GitHub refuses it unless it is a fast-forward.
   - **Refused because the remote's main moved** (`[rejected] (fetch first)` or `(non-fast-forward)`): the worktree goes back to its branch and integration starts over with a new fetch, at most 3 times in all (T14's loop); then the ticket is blocked with `main kept moving during integration`.
   - **Branch protection**: a push GitHub refuses for a protected branch or a ruleset (`GH006`, `GH013`) blocks the ticket with "main is protected on GitHub; use the Always pull request preset" instead of git's error.
   - **Any other failure** (a pre-receive hook, no permission) blocks the ticket with git's error: `cannot push to https://github.com/acme/demo: git push failed (exit 1): remote: … [remote rejected] (pre-receive hook declined)`. The message never holds credentials; git's output is cut to its last 20 lines.
   - **No network** pauses the run ([network outage](run-loop.md#network-outage)).
   - **Journal: `pushed`.**
3. Only now is local `main` fast-forwarded (`merge --ff-only` or `update-ref`, as T14). If it moved or the checkout got dirty in the meantime, it is left alone: the commit is already on GitHub, and the next integration's fetch catches `main` up. **Journal: `advanced`.**
4. Tag `ticket/<id>` and push [every ticket tag the remote lacks](#tags). A failed tag push doesn't block: the work is delivered, and the tag is pushed later. **Journal: `tagged`**, then `done` as in T14.

## Tags

A merged ticket's tag tells every clone that it is done, so tags travel both ways (T138; `services/git/ticket_tags.py`, `runloop/delivered.py`).

- **In:** every fetch also brings the remote's `ticket/*` tags into `refs/spoolhq/tags/*`, and forgets there what the remote no longer has. Your own tags are never changed, moved or deleted, whatever `fetch.pruneTags` says. A tag counts from either place, but only with an exact ticket id: anyone who can push chooses the names.
- **Out:** a local ticket tag that the remote lacks, and whose commit is in the remote's default branch, is pushed after every merge, and once in the background when SpoolHQ starts. Never with force, and never one of your other tags. This holds for every project with `git.remote`, wherever its plan is.
- **Until then** the project's page says `The tag of T04 isn't on GitHub yet; SpoolHQ tries again after the next merge`. It compares with what was last fetched and never asks GitHub.
- **A remote tag with the same name and another commit** stays, and so does yours. It is logged once.

## PR mode

1. Fetch first, merge, gates and the squash commit exactly as in direct mode; the merge policy picks PR mode on that squash.
2. Push the commit to the branch `spoolhq/<id>-<slug>` (the run branch's name from [git](git.md#paths-and-branch-names), with `spoolhq/` for `feat/`): a plain push. If that branch already exists on GitHub and is exactly a commit that this run pushed, it is deleted and pushed anew. With other commits the ticket is blocked: delete the branch there and integrate again. **Journal: `pushed`.**
3. Open a pull request against the default branch:
   - **Title:** `<id>: <title>`, one line, as the squash commit's subject.
   - **Body:** a **Why this needs you** section listing every merge-policy rule that holds (`needs_human` with the reviewer's summary first); the title; the ticket's `## Purpose` (else its `## Scope`); the "Done when" list with the reviewer's verdict and reason for each item; a table of the gates (command, pass/fail, duration); and the run id. All ticket and agent text is escaped: markdown specials are backslash-escaped and `&`, `<`, `>` and `@` become HTML entities, so markup and HTML show as text and nobody is mentioned. The body is cut at 60,000 characters.
   - If GitHub's API can't be reached or answers 5xx or 429, the run [pauses](run-loop.md#network-outage).
   - If GitHub refuses it, the pushed branch is deleted again and the ticket is blocked with `cannot open a pull request: <the API error>`.
4. The PR's number, URL and branch are stored on the run (run log schema 6), the journal row becomes `pr_open`, the worktree and its local branch are removed (the branch on GitHub holds the work), and the ticket and run wait in `awaiting_approval`: `T04 · PR #12 opened: https://github.com/acme/demo/pull/12`. `spool run all` stops there, as with any ticket that waits.

`spool run status` and `spool tickets show` show the pull request, and the API's run views carry `pr_number` and `pr_url`. `spool run approve` (and its alias `spool run integrate`) refuses such a ticket (`T04 waits on PR #12: …`): it is merged on GitHub.

## Polling pull requests

While the daemon runs, it checks the open pull requests of every project every 60 seconds; `spool github sync <project>` does it at once and prints a line per pull request. A pull request is open for SpoolHQ while its ticket's latest run waits in `awaiting_approval` with a PR number. Only SpoolHQ's own pull requests are read.

| GitHub says | What happens |
| --- | --- |
| Merged | Fetch; fast-forward local `main` if it is behind (a dirty main checkout **waits** for the next poll, untouched); tag `ticket/<id>` on the PR's merge commit and push [the tags](#tags); delete the PR branch; ticket and run `done`; the journal row `done` with the merge commit (so `spool run status` shows it as last merged). The `PROGRESS.md` entry is already in the squash commit. |
| A `CHANGES_REQUESTED` review newer than the last attempt | A new attempt, of kind `pr_changes`, in a worktree recreated from the PR branch's head. Its prompt includes the review's body and its inline comments (file and line), as untrusted text in their own fenced block inside the escaped `<previous_attempt>` block ([context](context.md)). Then the gates and the reviewer as usual; once approved, the new commits are pushed on top of the same branch, a fast-forward, never forced, and the ticket waits again. The pull request stays open. If the branch moved on GitHub in the meantime, the ticket is blocked rather than forced. |
| Closed without merging | Ticket and run `blocked`: `PR #12 was closed without merging`. |
| Still open, nothing new | Nothing. |

A review is answered once: the run records its id, and it counts as answered when an attempt began after that. So a review whose attempt couldn't start is taken up again at the next poll. A new attempt waits while another run is active in the project, the main checkout isn't clean or the repository's commands [aren't confirmed](project-yaml.md#confirming-the-commands), and is tried again at the next poll.

**API errors and rate limits never block a ticket.** A failed call is logged and the next poll tries again. A rate limit (`429`, or `403` with `X-RateLimit-Remaining: 0`) stops all calls until the time GitHub gave (`Retry-After`, else `X-RateLimit-Reset`, else 60 seconds). Untrusted text from the API (review bodies, comments) never reaches a shell, a template or git; branch names come from SpoolHQ's run log, not from the API.

## What blocks and what waits

| Situation | Result |
| --- | --- |
| Main checkout dirty, or a rebase/merge in progress there | Waits in `awaiting_approval`; `spool run integrate` continues. |
| Local `main` has commits the remote doesn't | Blocked, with the commits listed. |
| No network, or GitHub answers 5xx or 429 | The run [pauses](run-loop.md#network-outage) and tries again; blocked when the 26th try in a row fails, after about 12 hours. |
| The fetch fails otherwise (no access) | Blocked after one more try: `cannot fetch main from <remote>: <git error>`. |
| A ticket's acceptance cases can't be pushed | Blocked: `cannot commit T01's acceptance cases: …` ([SpoolHQ's own commits](#spoolhqs-own-commits)). |
| The push is refused because main moved, 3 times | Blocked: `main kept moving during integration`. |
| The repo's push URL points elsewhere | Blocked, before the fetch ([the guard](#a-push-url-that-points-elsewhere-blocks-pushing)). |
| The push fails for any other reason | Blocked, with git's error. |
| The tag push fails | Logged and shown on the project's page; the ticket is done, and the next merge or start of SpoolHQ [tries again](#tags). |
| PR mode without a GitHub token | Blocked, before anything is pushed. |
| The PR branch already exists with other commits | Blocked. |
| Opening the pull request fails | Blocked; the pushed branch is deleted again. |
| The PR waits for review | Waits in `awaiting_approval`. |
| The PR is merged but the main checkout is dirty | Waits; the next poll finishes it. |
| The PR is closed without merging | Blocked. |
| A GitHub API error or rate limit while polling | Nothing changes; the next poll tries again. |

## A push whose answer was lost

git can report an error although the commit is on GitHub. So before a run integrates again, and after the fetch, SpoolHQ looks whether the commit of its last integration is in the remote's default branch.

- **Direct mode:** it is, so that integration is finished as after a crash: local `main` moves, the tag is made and pushed, ticket and run are `done`. Nothing is merged twice, and it isn't taken for someone else's work.
- **PR mode:** the branch on GitHub is exactly the commit this run pushed, so it is deleted and pushed anew, never forced. If the lost answer was the one for opening the pull request, GitHub closes that pull request with its branch, and a new one is opened.
- **Acceptance cases:** the commit is on `main`, so the next fetch brings the cases and nothing is written again.

## Crash recovery

The journal ([integration](integration.md#crash-recovery)) has a state `pushed` between `committed` and `advanced`. At daemon startup, for a project with `git.remote`, every open row with a commit is checked against the remote first:

| Found | Recovery |
| --- | --- |
| After a fetch, the remote's default branch contains the commit | It was pushed. Local `main` is fast-forwarded if it can be (else left for the next fetch), the tag is created and pushed, and the integration finishes as in T14: ticket and run `done`, worktree removed. |
| The remote doesn't have it | It was not pushed: T14's recovery (local `main` hasn't reached it either, so the ticket waits in `awaiting_approval`). |
| The fetch fails | Nothing is done. The row is reported and stays open for the next startup. |

Running recovery twice changes nothing.

A pull request's row is `pr_open` once it is opened, so recovery leaves it alone; the poller finishes it. A crash between the push to the PR branch and opening the pull request leaves the branch on GitHub: the ticket waits as interrupted, and integrating again deletes it and pushes it anew, as long as nobody added commits.

## Tests

`tests/services/git/test_remote.py`, `tests/services/git/test_own.py`, `tests/services/runloop/test_delivery.py`, `tests/services/runloop/test_own_commits.py` and `tests/services/runloop/test_done_everywhere.py` (several clones) use a local bare repository as the remote: `url.<bare>.insteadOf https://github.com/acme/demo` in the test repository's config makes git use it, so no network is involved. `tests/services/runloop/test_pull_requests.py` adds `FakeGitHub`, an `httpx.MockTransport` that serves the pull request API and merges through the bare repository. Tests never read the real keychain: an autouse fixture installs an in-memory one (and `PYTHON_KEYRING_BACKEND` points subprocesses at keyring's null backend).

`tests/services/runloop/test_github_real.py` (`integration`, opt-in) pushes one ticket directly and opens one pull request (then closes it) against a real throwaway repository: set `SPOOLHQ_GITHUB_TEST_REPO=https://github.com/<you>/<repo>` and `SPOOLHQ_GITHUB_TEST_TOKEN`, with git able to push there through your own credential helper or SSH agent.
