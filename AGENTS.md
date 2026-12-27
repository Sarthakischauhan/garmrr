# garmrr

## What & why

Self-hosted GitHub App that reviews pull requests using one Symphony agent in an isolated Fly Sprite sandbox and reports only bugs backed by evidence. A wrong finding costs more trust than a missed one.

Flow: GitHub -> Cloudflare Worker -> Queue -> `POST /jobs` -> one Fly Sprite per PR -> posted review (Durable Object holds the lease; hosts are stateless, GitHub is the durable record, every step must be idempotent).

Packages: `packages/reviewer/` (Python), `packages/worker/` (Cloudflare Worker + Durable Object), `packages/review-queue/` (its UI in `app/`, no build step), `packages/site/`. The UI may import the Worker's `sample/`; the Worker imports neither of the others. Keep the root to what has to be there.

Layers of `packages/reviewer/` (one-way calls: `cli` and `server` -> `agent`, `sandbox`, which do not know each other; in the server `api` -> `services` -> `adapters`, `repositories`; all may use `models`; enforced by `packages/reviewer/tests/test_boundaries.py`):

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
cd packages/reviewer
uv sync --locked --all-extras
.venv/bin/python -m tests.instant
.venv/bin/python -m unittest -q
node --test "../*/tests/*.test.mjs"
uvx ruff@0.14.9 check --config pyproject.toml . ../../assets ../../.agents ../../.github
```

- Pull request code runs only inside the Sprite sandbox; nothing it returns is trusted.
- Prompts hold job rules; profiles hold character/model/tools (repos may override profiles, never prompts).
- Raise `VERSION` in `agent/version.py` when a change should make reviews different.
- Limits live in `runs.yaml`; reaching one posts findings collected so far.
- Use Conventional Commits (`fix(review): ...`); CI checks every non-merge commit. Never commit `.env` or `app.pem`. Commits carry only the person who asked for them as author.

## File names

- Name a file after what it holds or does (`verdict.py`), not after a role (`responder.py`, `helpers.py`, `manager.py`).
- A tool or addon file has the name of its tool or addon. Python files use snake_case. Guides go in `docs/`.
- A test goes in the folder of the layer it covers, such as `packages/reviewer/tests/agent/`. Only tests of the whole repository are directly in `tests/`.

## Code

- Subtract before you add: no dead code, one-caller wrappers or second way to run the same thing.
- Fix the root cause. Give shared state one owner. Validate outside data where it enters.
- Only top-of-file comments or module docstrings; no mid-file or inline comments.
- Put a limit or check inside a tool, not around model calls. Offer a profile, never run one on every review.
- Use what Symphony has before writing your own.

## Progressive disclosure

Read only what the task needs:
- Each package and layer has a `README.md` listing its files and scope—read before adding a file and keep it updated.
- `docs/product.md` (product promises), `docs/architecture.md` (event flow, sandboxes, tracing), `docs/usage.md` (commands/settings), `docs/queue.md` (review queue), `docs/setup.md`, `docs/render.md`.
- `docs/CONTRIBUTING.md` (targeted tests), `packages/reviewer/evals/README.md` (before changing prompts or tools).

<important if="you are opening a pull request or writing its description">
Read `.agents/skills/write-pull-requests/SKILL.md`.
</important>
