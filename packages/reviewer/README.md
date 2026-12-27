# reviewer

garmrr itself: a Python package that reviews a pull request with one agent and posts what it can back up.

| | |
| --- | --- |
| [`src/garmrr/agent/`](src/garmrr/agent/README.md) | The agent: prompts, profiles, skills, tools, addons and the file that runs them |
| [`src/garmrr/sandbox/`](src/garmrr/sandbox/README.md) | Where the code of a pull request runs: a Fly Sprite or a Docker container |
| [`src/garmrr/server/`](src/garmrr/server/README.md) | The GitHub App: jobs, pull requests, storage and wording |
| [`src/garmrr/cli/`](src/garmrr/cli/README.md) | The `garmrr` command |
| [`evals/`](evals/README.md) | Labeled cases, recorded sessions and the offline runner. Not shipped in the package |
| `tests/` | One folder for each of `agent`, `sandbox`, `server`, `cli` and `evals`. Tests of the whole repository are at the top |
| `Dockerfile`, `start.sh` | The image that Render and Compose run |

`cli` and `server` call `agent` and `sandbox`, which do not know each other. `tests/test_boundaries.py` checks that.

```sh
uv sync --locked --all-extras
.venv/bin/python -m tests.instant       # end to end, boundaries, Worker and UI, in seconds
.venv/bin/python -m unittest -q         # everything in Python
.venv/bin/python -m unittest discover -t . tests/agent   # one layer
```

Run `garmrr` itself from the root of the repository, which holds `.env` and `app.pem`. [Contributing](../../docs/CONTRIBUTING.md#test-each-part) shows how to try each part.
