### T101 · Reference images reach a read-only agent

A read-only agent can be given the user's screenshots on every backend, and only safe files get through. The groundwork for the design run (T103); nothing in the app uses it yet. *Depends on: T115 · 2.5 h*

- `with_images(policy, folder, files)` puts checked image files on a read-only policy: PNG or JPEG, inside the references folder, no symlinks, at most 5 MB each and 20 files.
- Every backend checks them again before it starts anything.
- Codex gets one `--image=<path>` per file; Claude Code and the Agent SDK open them with Read.
- The adapter names the images at the end of the prompt, as data.

Done when:

- [x] Codex's command line has one `--image` per file, and is unchanged without images
- [x] The prompts for Claude Code and the Agent SDK list the paths, and are unchanged without images
- [x] Files outside the folder, symlinks, non-images and oversized files are refused, in the policy and again before an agent starts
- [x] A writing role can't be given images
- [x] At least one real backend named the colours in the right order; for any other, the command to check it is in the report
- [x] T102, T103 and T111 are in the plan
- [x] Lint and tests pass, and CI is green on Linux

## Progress

- `services/agents/images.py` (new): `with_images`, the checks and the prompt block. `AgentPolicy` has `images` and `image_folder`; the folder is kept so that a run can repeat the "inside the folder" check, and images without one are refused.
- The check is the first thing `run` does in all three adapters and `FakeRunner`, before the backend is even asked for its version.
- `escape_closing_tag` moved from `services/context` to `core/prompt_text.py`, because `services/agents` may not import `services/context`.
- A comma anywhere in the absolute path is refused, not only in the repo-relative part: Codex gets the absolute path and splits it there.
- Real check, 2026-12-24, Codex CLI 0.179.0 with `gpt-6-luna` on a ChatGPT login: the bands were blue, green, red, yellow and the answer was `blue, green, red, yellow`, with no command run.
- Not checked with a real model: Claude Code and the Agent SDK, which have no login on this machine. The commands are in [agents.md](../agents.md#reference-images).
- Tests: `tests/services/agents/test_images.py`, and the opt-in `test_real_images.py`.
- Decisions 753 to 755.
