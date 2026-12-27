# src

Everything that runs. Each folder has a README that leads one level deeper.

| | |
| --- | --- |
| [`garmrr/`](garmrr/README.md) | The Python package: the agent, its sandbox, the server that posts for it and the `garmrr` command |
| [`worker/`](worker/README.md) | The Cloudflare Worker: takes GitHub's webhooks, queues them for garmrr and answers the review queue |
| [`web/`](web/README.md) | The review queue in the browser. The Worker serves it |

An event goes GitHub → `worker/` → `garmrr/` → GitHub. A person goes browser → `web/` → `worker/` → GitHub. The Python package never imports the other two and meets the Worker only over HTTP. The wheel holds `garmrr/` alone.
