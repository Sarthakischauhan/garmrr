# Contributing

garmrr is a Python package with a small Cloudflare Worker and its page in front. You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Node 22. The tests also use `rg`, `bash` and `timeout` (on macOS: `brew install ripgrep coreutils`).

## Check your work

```sh
cd packages/reviewer
uv sync --locked --all-extras
.venv/bin/python -m tests.instant
.venv/bin/python -m unittest -q
node --test "../*/tests/*.test.mjs"
uvx ruff@0.14.9 check --config pyproject.toml . ../../assets ../../.agents ../../.github
uv build
```

Tests use fake GitHub and model responses, so they need no keys. `tests.instant` runs the fast full-stack E2E, regression, boundary and Worker suite in one command. Before you change a prompt or a tool, read [evals/README.md](../packages/reviewer/evals/README.md).

## Test each part

Install the command once, then run it from the root of the repository, which holds `.env` and `app.pem`.

```sh
uv tool install './packages/reviewer[sprites,tracing]'
garmrr review https://github.com/owner/name/pull/7
```

That reviews the pull request in one process, with no server or queue, and prints the findings. Add `--publish` to post them, `--sandbox docker` or `--sandbox sprites` to choose where tests run, or `--model openai:gpt-5.4-mini`. The app must be installed on the repository. Do not use `--publish` while a running garmrr is reviewing the same pull request, or both may post.

| Part | Command |
| --- | --- |
| One layer, from `packages/reviewer/` | `.venv/bin/python -m unittest discover -t . tests/agent` |
| Settings | `garmrr doctor` |
| Review and harness | `garmrr review <PR link>` |
| A local diff, patches only | `garmrr review --local --base origin/main` |
| Fly Sprites | `garmrr sandbox-check` |
| Langfuse | `garmrr trace-check` |
| Worker and review queue | `node --test "packages/*/tests/*.test.mjs"` |
| Review queue with sample data | `node packages/review-queue/preview.mjs` |
| Edge, queue, garmrr and Sprites together | `docker compose up -d --build --wait edge garmrr`, then `garmrr send <PR link>` |

`send` signs the event GitHub would send, so it needs no tunnel and no change to the app. A commit that was already reviewed is skipped.

## Layout

Start at [packages](../packages/README.md). Every folder there has a README that leads one level deeper. [AGENTS.md](../AGENTS.md) has the rules for where code goes and how files are named, and `packages/reviewer/tests/test_boundaries.py` enforces them.

## Pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/), such as `fix(review): ...`. CI checks every commit.
- Say what changed, why, how and what you checked.
- Contributions are under the [MIT license](../LICENSE).
- garmrr reviews every pull request here. Reply to a finding if you think it is wrong.
