# garmrr

The Python package: it reviews a pull request with one agent and posts what it can back up.

| | |
| --- | --- |
| [`agent/`](agent/README.md) | The agent: prompts, profiles, skills, tools, addons and the file that runs them |
| [`sandbox/`](sandbox/README.md) | Where the code of a pull request runs: a Fly Sprite or a Docker container |
| [`server/`](server/README.md) | The GitHub App: jobs, pull requests, storage and wording |
| [`cli/`](cli/README.md) | The `garmrr` command |

`cli` and `server` call `agent` and `sandbox`, which do not know each other. `tests/test_boundaries.py` checks that. Tests are in `tests/`, in a folder with the name of the layer, and [`evals/`](../../evals/README.md) measures the reviews.
