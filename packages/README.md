# packages

Everything that runs, one folder each. Every folder has a README that says what is inside and leads one level deeper.

| | |
| --- | --- |
| [`reviewer/`](reviewer/README.md) | Reviews pull requests. The agent, the server that posts for it, the `garmrr` command and the evals. Python, runs on Render |
| [`worker/`](worker/README.md) | Receives GitHub's webhooks, queues them for the reviewer, and answers the review queue. Cloudflare Worker |
| [`review-queue/`](review-queue/README.md) | The review queue people see in the browser. The Worker serves it |
| [`site/`](site/README.md) | The landing page. GitHub Pages |

An event goes GitHub → `worker/` → `reviewer/` → GitHub. A person goes browser → `review-queue/` → `worker/` → GitHub. The code follows the same direction: `review-queue/` may import the sample data of `worker/`, `worker/` imports nothing from the others, and `reviewer/` meets the Worker only over HTTP.
