# Contributing

garmrr is a Python package with a small Cloudflare Worker in front. You need Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and Node 22. The tests also use `rg`, `bash` and `timeout` (on macOS: `brew install ripgrep coreutils`).

## Check your work

```sh
uv sync --locked --all-extras
.venv/bin/python -m tests.instant
.venv/bin/python -m unittest -q
node --test "edge/*.test.mjs"
uvx ruff@0.14.9 check
uv build
```

Tests use fake GitHub and model responses, so they need no keys. `tests.instant` runs the fast full-stack E2E, regression, boundary and Worker suite in one command. Before you change a prompt or a tool, read [evals/README.md](evals/README.md).

## Test each part

Install the command once, then run it from the folder that holds `.env` and `app.pem`.

```sh
uv tool install '.[sprites,tracing]'
garmrr review https://github.com/owner/name/pull/7
```

That reviews the pull request in one process, with no server or queue, and prints the findings. Add `--publish` to post them, `--sandbox docker` or `--sandbox sprites` to choose where tests run, or `--model openai:gpt-5.4-mini`. The app must be installed on the repository. Do not use `--publish` while a running garmrr is reviewing the same pull request, or both may post.

| Part | Command |
| --- | --- |
| Settings | `garmrr doctor` |
| Review and harness | `garmrr review <PR link>` |
| A local diff, patches only | `garmrr review --local --base origin/main` |
| Fly Sprites | `garmrr sandbox-check` |
| Langfuse | `garmrr trace-check` |
| Worker, queue and review queue logic | `node --test "edge/*.test.mjs"` |
| Review queue with sample data | `node edge/preview/server.mjs` |
| Edge, queue, garmrr and Sprites together | `docker compose up -d --build --wait edge garmrr`, then `garmrr send <PR link>` |

`send` signs the event GitHub would send, so it needs no tunnel and no change to the app. A commit that was already reviewed is skipped.

## Layout

| Path | What it holds |
| --- | --- |
| [`src/garmrr/agent/`](src/garmrr/agent/README.md) | The agent: prompts, profiles, skills, tools, addons and the file that runs them |
| [`src/garmrr/sandbox/`](src/garmrr/sandbox/README.md) | Where the code of a pull request runs: a Fly Sprite or a Docker container |
| [`src/garmrr/server/`](src/garmrr/server/README.md) | The GitHub App: jobs, pull requests, storage and wording |
| [`src/garmrr/cli/`](src/garmrr/cli/README.md) | The `garmrr` command |
| `edge/` | `worker.mjs` receives webhooks and drives the Queue. `owner.mjs` leases pull requests, `health.mjs` checks garmrr and sends alerts, `chips.mjs` draws model names. The [review queue](docs/queue.md) is `app/` in the browser, `queue.mjs` its API, `session.mjs` the sign-in, `github.mjs` GitHub as the signed-in person, `sections.mjs` the rules and `findings.mjs` the reader of garmrr's comments. `preview/` plays GitHub with sample data |
| `evals/` | Labeled cases, recorded sessions and the offline runner. Not shipped in the package |
| `tests/`, `deploy/`, `site/` | Tests, deployment helpers and the website |

[AGENTS.md](AGENTS.md) has the rules for where code goes and how files are named. `tests/test_boundaries.py` enforces them.

## Pull requests

- Use [Conventional Commits](https://www.conventionalcommits.org/), such as `fix(review): ...`. CI checks every commit.
- Say what changed, why, how and what you checked.
- Contributions are under the [MIT license](LICENSE).
- garmrr reviews every pull request here. Reply to a finding if you think it is wrong.
