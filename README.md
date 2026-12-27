<p align="center"><img src="assets/garmrr-256.png" width="128" alt="Garmr, a white pixel wolf-dog on purple"></p>

<h1 align="center">garmrr</h1>

<p align="center">A self-hosted GitHub App that reviews pull requests and backs up every bug it reports.</p>

<p align="center"><a href="docs/setup.md">Setup</a> · <a href="docs/usage.md">Usage</a> · <a href="docs/queue.md">Review queue</a> · <a href="docs/architecture.md">How it works</a> · <a href="docs/render.md">Free hosting</a> · <a href="docs/CONTRIBUTING.md">Contributing</a> · <a href="docs/SECURITY.md">Security</a></p>

- **Evidence for every bug.** A finding must sit on a changed line and quote code that is really there. With a sandbox, garmrr also runs a test on the old and the new code to reproduce the bug.
- **It reads beyond the diff:** callers, tests, history and the version before the change.
- **It follows up.** On new commits it checks its open findings again, shows what fixed them and resolves the conversation. Reply to a finding to discuss it.
- **It says whether the change looks safe to merge.** Approving and blocking are off until you turn them on, and it never merges.

## Try it

You need Docker, [a GitHub App](docs/setup.md#1-register-the-github-app), a [Fly Sprites](docs/render.md#1-prepare-credentials) token and a model key.

```sh
cp .env.example .env   # fill in the keys, and save the app's key as app.pem
docker compose up -d --build
```

[Setup](docs/setup.md) has every step. Nothing is posted until you set `PUBLISH=true`, but the code under review already goes to your model provider. [Security](docs/SECURITY.md) lists what goes where.

## Talk to it

Comment on a pull request:

| Command | What it does |
| --- | --- |
| `/garmrr` or `@garmrr` | Review now |
| `/garmrr focus on error handling` | Review now, look at this first and reply |
| `@garmrr does this break old clients?` | Review now and reply to the question |
| `/garmrr full` | Review the whole pull request again |
| `/garmrr pause`, `/garmrr resume` | Turn automatic reviews off and on |

[Usage](docs/usage.md) covers the rest, including per-repository rules, approvals and labels. The [review queue](docs/queue.md) shows every open pull request in one place, with whose turn it is, and lets you approve, comment and merge there.

## How it works

```mermaid
flowchart TD
    GH[GitHub] --> W[Cloudflare Worker]
    W --> Q[Cloudflare Queue]
    Q --> J["garmrr process: /jobs"]
    J <-->|lease, done receipts| DO[Durable Object]
    J --> A[Review agent]
    A <-->|read, test| S[One Fly Sprite per PR]
    A --> P[Posted review]
    P --> GH
```

The agent runs on [Symphony](https://github.com/Sarthakischauhan/symphony). `docker compose up` runs the same pieces on one machine. [How garmrr works](docs/architecture.md) has the details, and [evals](packages/reviewer/evals/README.md) shows how its reviews are measured.

## Where things are

The code is in [packages](packages/README.md), and each folder there explains itself.

| | |
| --- | --- |
| [`reviewer/`](packages/reviewer/README.md) | Reviews pull requests. The agent, the server that posts for it, the `garmrr` command and the evals. Python, runs on Render |
| [`worker/`](packages/worker/README.md) | Receives GitHub's webhooks, queues them for the reviewer, and answers the review queue. Cloudflare Worker |
| [`review-queue/`](packages/review-queue/README.md) | The review queue people see in the browser. The Worker serves it |
| [`site/`](packages/site/README.md) | The landing page. GitHub Pages |

[`docs/`](docs/) holds the guides. `assets/` holds the logo and the chips that posted comments load, so it cannot move.

## License

[MIT](LICENSE)
