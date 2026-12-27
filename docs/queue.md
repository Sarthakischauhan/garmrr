# Review queue

One page for every open pull request in the repositories garmrr is installed on: what changed, what garmrr found, which reviews are missing and whose turn it is. You approve, request changes, comment, reply, resolve and merge there, and GitHub shows it under your own name.

It lives on the Cloudflare Worker, at the Worker's own address. `/owner/name/pull/7` opens a pull request, so replacing `github.com` in a link with that address works.

Try it with sample data, no settings and no GitHub:

```sh
node packages/review-queue/preview.mjs
```

## Where a pull request goes

A pull request is in one section, with the person who has to move next. The first rule that fits decides, and the row says why.

| Section | Yours | Someone else's |
| --- | --- | --- |
| Needs your review | | You were asked, nobody has reviewed yet, new commits followed your review, or your comments were all answered |
| Returned to you | Changes requested, open findings, conversations to answer, failed checks or conflicts | |
| Ready to merge | Approved. If no review is required and nobody was asked, garmrr finding nothing is enough | Approved |
| Waiting for reviewers | Everything else | Someone else was asked |
| Waiting for author | | Changes requested, or your comments wait for an answer |
| Drafts, Recently merged | Drafts, and merges of the last seven days | The same |

`packages/worker/api/sections.mjs` holds the rules.

## What garmrr is doing

| Shown | Means |
| --- | --- |
| Queued, Reviewing | An event for the newest commit waits in the Queue, or garmrr holds the lease and renews it |
| On an older commit | The review that runs now started before the last push |
| Stalled | The lease ran out in the middle of a review. The Queue starts it again within a minute |
| Gave up | Three tries failed, or the model account is out of quota |
| New commits, Not reviewed | The last overview is about an older commit, or there is none |
| All clear, Partly checked, findings | What the overview and the open conversations on GitHub say |

A pause command and a review that runs from the command line do not show here.

## Where the data comes from

- **GitHub** is the record. The page asks it again every 30 seconds while it is open, when you come back to it and after everything you send.
- **The Durable Object** of each pull request adds only what garmrr does right now. It already holds the lease. It keeps no code and no text.
- **Your access** is GitHub's. The queue asks with your own token, so it lists only what you can see and can do only what both you and the app may do.
- **Your sign-in** is an encrypted cookie that lasts up to eight hours. The Worker stores no tokens.
- **Unsent comments** stay in your browser. Each one goes out for the commit you wrote it on.

## New commits while you read

The diff stays at the commit you opened. When a push arrives, the page says so and takes back **Merge** and **Approve** until you choose **Show them**. A push between two looks at GitHub is refused by GitHub for a merge and by the Worker for an approval. Checks, conversations and what garmrr is doing keep up all the time.

## Set up

1. In the [GitHub App's settings](https://github.com/settings/apps), under **General**, add the callback URL `https://YOUR-WORKER.workers.dev/auth/callback` and leave **Expire user authorization tokens** on. Copy the **Client ID** and generate a client secret.
2. Under **Permissions**, set **Checks** and **Commit statuses** to read-only, and accept the change where the app is installed. Without it, the queue works and leaves checks out. Pull requests, Issues and Contents already have what it needs.
3. Give the Worker its settings and deploy it. `SESSION_SECRET` is a new random string from `openssl rand -hex 32`. Changing it signs everyone out.

```sh
npx wrangler@4 secret put GITHUB_CLIENT_ID --config packages/worker/wrangler.jsonc
npx wrangler@4 secret put GITHUB_CLIENT_SECRET --config packages/worker/wrangler.jsonc
npx wrangler@4 secret put SESSION_SECRET --config packages/worker/wrangler.jsonc
npx wrangler@4 deploy --config packages/worker/wrangler.jsonc
```

4. Deploy garmrr itself too. It now tells the Worker which commit it reviews, and until then the queue shows no running reviews.

Set `BOT_LOGIN` on the Worker if your app is not called `garmrr[bot]`. With Docker Compose, put the three values in `.env` and add `http://localhost:8787/auth/callback` as another callback URL.

## Limits

- GitHub lets nobody approve their own pull request. On yours the queue offers comments and the merge.
- It shows the 30 repositories with the latest pushes, the 40 pull requests of each that changed last and the first 300 files of a pull request, and says when something is left out.
- Cloudflare Free gives each request 10 ms of processor time. A very large pull request can need more and then does not open here.
- Diffs are unified, not side by side. You can comment on the lines of the diff, not on the rest of a file.
- A suggested change has to be committed on GitHub, which offers no way to do it from outside.
