# garmrr

## What & why

Self-hosted GitHub App with one persistent Symphony agent per pull request. It works in an isolated Fly Sprite sandbox and decides itself how to look and what to say. A wrong finding costs more trust than a missed one.

Flow: GitHub -> Cloudflare Worker -> Queue -> `POST /jobs` -> one Fly Sprite per PR -> posted review (a Durable Object holds the lease; GitHub is the durable record, every step must be idempotent, and losing the disk may cost the agent its history but nothing else).

`src/` holds `garmrr/` (the Python package), `worker/` (Cloudflare Worker + Durable Object) and `web/` (the review queue it serves, `web/app/`, no build step). This is a Python project: `web/` may import the `sample/` data of `worker/`, nothing else crosses between the three. Keep the root small.

Layers of `src/garmrr/` (one-way calls: `cli` and `server` -> `agent`, `sandbox`, which do not know each other; in the server `api` -> `services` -> `adapters`, `repositories`; all may use `models`; enforced by `tests/test_boundaries.py`):

| Path | Responsibility |
| --- | --- |
| `src/garmrr/agent/` | The agent: `prompts/`, `profiles/`, `skills/`, `tools/`, `addons/`, limits and tracing (no GitHub) |
| `src/garmrr/agent/models/` | Pure data, rules, parsing (no I/O) |
| `src/garmrr/sandbox/` | Where pull request code runs; `fly.py` alone owns Sprites, `guest.py` is stdlib-only |
| `src/garmrr/server/api/` | HTTP endpoints |
| `src/garmrr/server/services/` | Use cases and decisions (no HTTP, no env vars) |
| `src/garmrr/server/adapters/` | External systems; all PR I/O via `adapters/github/pull_request.py` |
| `src/garmrr/server/repositories/` | All SQL |
| `src/garmrr/server/models/` | Commands, verdict and all wording (no I/O) |
| `src/garmrr/cli/` | `garmrr` CLI (no direct HTTP) |
| `evals/` | Offline scoring (never imported by `garmrr`) |

## How

```sh
uv sync --locked --all-extras
.venv/bin/python -m tests.instant
.venv/bin/python -m unittest -q
node --test "tests/*/*.test.mjs"
uvx ruff@0.14.9 check
```

- Pull request code runs only inside the Sprite sandbox; nothing it returns is trusted.
- Commits, commands and comments all wake the same agent through `wake`, with one prompt and one set of tools. Never add a second path for one of them. Any other event wakes the profiles that name it under `wakes`, through `events.py`.
- The agent hands in its whole review once, through `finish`. Its tools check only what GitHub or safety needs. Trust the model with the rest.
- Prompts hold job rules; profiles hold character, way of writing, model and tools (repos may override profiles, never prompts).
- Raise `VERSION` in `agent/version.py` when a change should make reviews different.
- Limits live in `runs.yaml`; reaching one posts what the agent had handed in.
- Use Conventional Commits (`fix(review): ...`); CI checks every non-merge commit. Never commit `.env` or `app.pem`. Commits carry only the person who asked for them as author.

## File names

- Name a file after what it holds or does (`verdict.py`), not after a role (`responder.py`, `helpers.py`, `manager.py`).
- A tool or addon file has the name of its tool or addon. Python files use snake_case. Guides go in `docs/`.
- A test goes in the folder of the layer it covers, such as `tests/agent/` or `tests/web/`. Only tests of the whole repository are directly in `tests/`.

## Code

- Subtract before you add: no dead code, one-caller wrappers or second way to run the same thing.
- Fix the root cause. Give shared state one owner. Validate outside data where it enters.
- Only top-of-file comments or module docstrings; no mid-file or inline comments.
- Put a limit or check inside a tool, not around model calls. Offer a profile, never run one on every review.
- Use what Symphony has before writing your own.

## Progressive disclosure

Read only what the task needs:
- Each folder of `src/` and each layer has a `README.md` listing its files and scope—read before adding a file and keep it updated.
- `docs/product.md` (product promises), `docs/architecture.md` (event flow, sandboxes, tracing), `docs/usage.md` (commands/settings), `docs/queue.md` (review queue), `docs/setup.md`, `docs/render.md`.
- `docs/CONTRIBUTING.md` (layout and targeted tests), `evals/README.md` (before changing prompts or tools).

<important if="you are opening a pull request or writing its description">
Read `.agents/skills/write-pull-requests/SKILL.md`.
</important>
