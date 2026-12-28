# Contributing

garmrr is a Python package with a small Cloudflare Worker and its page in front. You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Node 22. The tests also use `rg`, `bash` and `timeout` (on macOS: `brew install ripgrep coreutils`).

## Check your work

```sh
uv sync --locked --all-extras
.venv/bin/python -m tests.instant
.venv/bin/python -m unittest -q
node --test "tests/*/*.test.mjs"
uvx ruff@0.14.9 check
uv build
```

Tests use fake GitHub and model responses, so they need no keys. `tests.instant` runs the fast full-stack E2E, regression, boundary and Worker suite in one command. Before you change a prompt or a tool, read [evals/README.md](../evals/README.md).

## Test each part

Install the command once, then run it from the folder that holds `.env` and `app.pem`.

```sh
uv tool install '.[sprites,tracing]'
garmrr review https://github.com/owner/name/pull/7
```

That reviews the pull request in one process, with no server or queue, and prints the findings. Add `--publish` to post them, `--sandbox docker` or `--sandbox sprites` to choose where tests run, or `--model openai:gpt-5.4-mini`. The app must be installed on the repository. Do not use `--publish` while a running garmrr is reviewing the same pull request, or both may post.

| Part | Command |
| --- | --- |
| One layer | `.venv/bin/python -m unittest discover -t . tests/agent` |
| Settings | `garmrr doctor` |
| Review and harness | `garmrr review <PR link>` |
| One pull request, printed and not posted | `local/run.sh try <PR link>` |
| A local diff, patches only | `garmrr review --local --base origin/main` |
| Fly Sprites | `garmrr sandbox-check` |
| Langfuse | `garmrr trace-check` |
| Every test, in a container | `local/run.sh test` |
| Worker and review queue | `node --test "tests/*/*.test.mjs"` |
| Review queue with sample data | `node src/web/preview.mjs` |
| Edge, queue, garmrr and Sprites together | `docker compose up -d --build --wait edge garmrr`, then `garmrr send <PR link>` |

`send` signs the event GitHub would send, so it needs no tunnel and no change to the app. A commit that was already reviewed is skipped.

## Layout

Start at [src](../src/README.md). Each folder there has a README that leads one level deeper. `tests/` mirrors it, and tests of the whole repository are at its top. [AGENTS.md](../AGENTS.md) has the rules for where code goes and how files are named, and `tests/test_boundaries.py` enforces them.

## Pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/), such as `fix(review): ...`. CI checks every commit.
- Say what changed, why, how and what you checked.
- Contributions are under the [MIT license](../LICENSE).
- garmrr reviews every pull request here. Reply to a finding if you think it is wrong.
