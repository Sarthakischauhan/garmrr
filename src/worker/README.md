# worker

The Cloudflare Worker in front of the [Python package](../garmrr/README.md). It also answers the [review queue](../web/README.md) and serves its page. Nothing here is built or installed: what is in the repository is what runs.

`worker.mjs` is where every request, queued event and cron tick enters. It only picks who handles it.

| | |
| --- | --- |
| `delivery/` | GitHub to garmrr: webhooks, the Queue, leases and health |
| `api/` | The review queue's API and its sign-in |
| `wrangler.jsonc` | Settings for Cloudflare: the Queue, the Durable Objects, the cron and where the page is |
| `chips.mjs` | Draws the model and profile names in GitHub comments |
| `sample/` | Invented pull requests and a GitHub that plays them, for the tests and the preview of the review queue |

Reviews keep working if the review queue breaks: `delivery/` does not use `api/`. `api/` asks `delivery/owner.mjs` what garmrr is doing and nothing else there. `layers.test.mjs` checks both. Tests are in `tests/worker/`: `node --test "tests/worker/*.test.mjs"`.

## delivery

| | |
| --- | --- |
| `webhook.mjs` | Takes a webhook and puts it on the Queue |
| `deliver.mjs` | Hands queued events to garmrr, and raises the alarm for the ones it gave up on |
| `lease.mjs` | Lets garmrr claim, renew and give back a pull request, and read and add to its log |
| `owner.mjs` | One Durable Object per pull request: its lease, the agent's log, and what garmrr is doing there |
| `health.mjs` | Checks garmrr and sends alerts |
| `signature.mjs` | Signs and checks messages |

## api

| | |
| --- | --- |
| `routes.mjs` | The addresses under `/api/` and what they answer |
| `queue.mjs` | Every open pull request, in its section |
| `pull.mjs` | One pull request with its files, conversations and checks |
| `actions.mjs` | Reviews, comments, replies and merges |
| `sections.mjs` | Whose turn it is, and what blocks a merge |
| `findings.mjs` | Reads garmrr's own comments back |
| `github.mjs` | GitHub as the signed-in person |
| `session.mjs` | Sign-in with GitHub, kept in an encrypted cookie |
