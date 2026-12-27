# edge

The Cloudflare Worker in front of garmrr, and the [review queue](../docs/queue.md) it serves. Nothing here is built or installed: what is in the repository is what runs.

## The Worker

| | |
| --- | --- |
| `worker.mjs` | Receives webhooks, drives the Queue and hands out the routes below |
| `owner.mjs` | One Durable Object per pull request: its lease, and what garmrr is doing there |
| `health.mjs` | Checks garmrr and sends alerts |
| `chips.mjs` | Draws model names |
| `signature.mjs` | Signs and checks messages |
| `queue.mjs` | The review queue's API |
| `session.mjs` | Sign-in with GitHub, kept in an encrypted cookie |
| `github.mjs` | GitHub as the signed-in person |
| `sections.mjs` | Whose turn it is, and what blocks a merge |
| `findings.mjs` | Reads garmrr's own comments back |
| `preview/` | Plays GitHub with sample data: `node edge/preview/server.mjs` |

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
