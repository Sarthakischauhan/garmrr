# edge

The Cloudflare Worker in front of garmrr, and the [review queue](../docs/queue.md) it serves. Nothing here is built or installed: what is in the repository is what runs.

## The Worker

`worker.mjs` is where every request, queued event and cron tick enters. It only picks who handles it.

| | |
| --- | --- |
| `delivery/` | GitHub to garmrr: webhooks, the Queue, leases and health |
| `api/` | The review queue's API and its sign-in |
| `app/` | The review queue in the browser |
| `chips.mjs` | Draws the model and profile names in GitHub comments |
| `preview/` | Plays GitHub with sample data: `node edge/preview/server.mjs` |
| `tests/` | One file for each folder: `node --test "edge/tests/*.test.mjs"` |

Reviews keep working if `api/` and `app/` break: `delivery/` uses neither. `api/` asks `delivery/owner.mjs` what garmrr is doing and nothing else there. `layers.test.mjs` checks both.

### delivery

| | |
| --- | --- |
| `webhook.mjs` | Takes a webhook and puts it on the Queue |
| `deliver.mjs` | Hands queued events to garmrr, and raises the alarm for the ones it gave up on |
| `lease.mjs` | Lets garmrr claim, renew and give back a pull request |
| `owner.mjs` | One Durable Object per pull request: its lease, and what garmrr is doing there |
| `health.mjs` | Checks garmrr and sends alerts |
| `signature.mjs` | Signs and checks messages |

### api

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

## The app

`app/` is the review queue in the browser. A folder uses only the ones above it in this table, and `app.test.mjs` checks that.

| | |
| --- | --- |
| `vendor/` | Preact with htm, in one file |
| `ui/` | Pieces that know nothing about pull requests: buttons, chips, avatars, icons, the dog, notices, the box to write in |
| `data/` | No markup: the API, addresses, keyboard shortcuts, the queue, one pull request with its actions, and the unsent review |
| `facts/` | Facts of a pull request that several pages show: checks, reviewers, size, severity, what garmrr is doing |
| `shell/` | Around every page: the top bar, sign-in, the list of keys, short messages |
| `inbox/` | The queue: sidebar, sections and rows |
| `files/` | The Files tab: tree, diff and conversations |
| `pull/` | One pull request: header, what blocks the merge, findings, and the review panel |
| `app.mjs` | Picks the page and moves between pull requests |

`styles/` has one sheet for each of those folders (`ui.css` also covers `facts/`), after `tokens.css`, the only place that names a color, and `base.css` for bare elements. A component's rules sit inside its own class.

To add something, look in `ui/` and `facts/` first. A component moves there once a second folder needs it.
