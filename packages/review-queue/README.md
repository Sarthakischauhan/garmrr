# review-queue

The page for every open pull request: whose turn it is, what garmrr found, and the buttons to approve, comment and merge. [What it does](../../docs/queue.md) is in the docs. Nothing is built or installed: what is in `app/` is what the browser gets.

Try it with sample data, no settings and no GitHub:

```sh
node packages/review-queue/preview.mjs
```

| | |
| --- | --- |
| `app/` | The page itself. [worker](../worker/README.md) serves this folder and answers its calls to `/api/` |
| `preview.mjs` | The page on this machine, with the real Worker behind it and its `sample/` data |
| `tests/` | `node --test "packages/review-queue/tests/*.test.mjs"` |

## app

A folder uses only the ones above it in this table, and `app.test.mjs` checks that.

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
