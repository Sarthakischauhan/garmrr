# garmrr on Render Free

Deploy garmrr on one Render Free web service behind a Cloudflare Worker, Queue and Durable Object, with one Fly Sprite per pull request. No tunnel or paid database is needed. See [architecture](architecture.md) for the event flow and sandbox model.

## Cost estimate

| Resource | Trial assumption | Estimated cost |
| --- | --- | --- |
| Render web service | Free plan, one instance, within workspace allowances | $0 fixed |
| Cloudflare Worker, Queues and Durable Objects | Free plan, within daily quotas | $0 fixed |
| Fly.io Sprites | 100 sessions, 60s each, avg 1 CPU / 1 GB RAM / 1 GB hot disk | $0.10 before credits |
| GPT-5.4 mini | 100 reviews avg 50k input + 3k output tokens | $5.10 |
| Example total | 100 reviews with one sandbox each | **$5.20** |

Illustrative USD excluding taxes, retries and cold storage. Uncapped runs can exceed this; set spending alerts before opening the app to outside contributors.

[Render Free](https://render.com/docs/free) · [Queue pricing](https://developers.cloudflare.com/queues/platform/pricing/) · [Fly Sprites rates](https://fly.io/sprites/) · [Model rates](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

## 1. Prepare credentials

Keep the GitHub App private until verified, installed on one trusted repository. Confirm permissions (pull requests, issues, contents read/write) and subscriptions (`pull_request`, `issue_comment`, `pull_request_review_comment`, `pull_request_review_thread`). Generate a separate 32-byte shared secret for Cloudflare and Render with `openssl rand -hex 32`.

Use a dedicated Fly organization on Sprites 2 and create a prefix-limited token:

```sh
fly auth login
fly tokens create sprites --org YOUR_ORG --name garmrr --name-prefix garmrr-
```

Put the token in `.env` as `SPRITES_TOKEN` and verify the sandbox before deploying (uses no GitHub App or model key):

```sh
uv run garmrr sandbox-check
```

The Fly Free plan allows three Sprites in total, so keep `REVIEW_WORKERS=1`.

## 2. Create the Cloudflare resources, then deploy Render

From the checkout root with Node 22+:

```sh
npx wrangler@4 login
npx wrangler@4 queues create garmrr-reviews
npx wrangler@4 queues create garmrr-failed
npx wrangler@4 deploy --config src/worker/wrangler.jsonc
npx wrangler@4 secret put QUEUE_SECRET --config src/worker/wrangler.jsonc
```

Copy the HTTPS `workers.dev` origin. In [Render](https://dashboard.render.com/), create a Blueprint from `Sarthakischauhan/garmrr` on `main` using `render.yaml` (one Free Docker web service, no disk, auto-deploy off).

Set these secret environment variables in the Render dashboard:

| Render variable | Source |
| --- | --- |
| `COORDINATOR_URL` | Worker HTTPS origin only, without `/lease` |
| `APP_ID` | Numeric GitHub App ID |
| `INSTALLATION_ID` | Comma-separated allowed installation IDs (from GitHub Settings → Applications → Configure). Startup fails if empty; use `*` only if anyone may spend credits |
| `APP_PRIVATE_KEY` | Full multiline `app.pem` including header and footer, with real newlines |
| `QUEUE_SECRET` | 32-byte shared secret from step 1 |
| `SPRITES_TOKEN` | Prefix-limited Fly token |
| `OPENAI_API_KEY` | For [Vercel AI Gateway](setup.md#vercel-ai-gateway), replace in `render.yaml` with `AI_GATEWAY_API_KEY` (include both for mixed routing) |

Verify readiness and route protection before connecting GitHub:

```sh
export ORIGIN=https://YOUR-SERVICE.onrender.com
curl -fsS "$ORIGIN/readyz"
for route in jobs review answer runs webhook; do
  curl -s -X POST -o /dev/null -w "$route %{http_code}\n" "$ORIGIN/$route"
done
```

Expect `/readyz` `200`, unsigned `/jobs` `401` and the remaining POSTs `404`.

## 3. Finish Worker configuration

Use the Render origin for `BACKEND_URL` without `/jobs`, the GitHub App's existing webhook secret for `WEBHOOK_SECRET`, and ensure `QUEUE_SECRET` matches the value configured on Render:

```sh
npx wrangler@4 secret put BACKEND_URL --config src/worker/wrangler.jsonc
npx wrangler@4 secret put WEBHOOK_SECRET --config src/worker/wrangler.jsonc
```

Verify an unsigned POST to `/webhook` returns `401`. Optionally configure alerts (Slack incoming webhook, or Discord with `/slack` appended):

```sh
npx wrangler@4 secret put ALERT_URL --config src/worker/wrangler.jsonc
```

## 4. Cut over and verify

1. Stop local containers. Set the GitHub App webhook URL to `https://YOUR-WORKER.workers.dev/webhook` with SSL verification enabled. A signed ping returns `204`.
2. Open a non-draft PR with a simple testable regression. Expect `202` in GitHub, `dry run finding` lines and matching Sprite create/delete logs in Render, and no GitHub comment.
3. Wait for the queue to drain. Set `PUBLISH=true` in Render, apply and wait for readiness. Comment `/garmrr full` on the PR, confirm one review is posted, redeliver the event to verify deduplication, and test waking after 15 minutes idle.
4. To stop: deactivate the GitHub webhook, pause queue consumption, set `PUBLISH=false`, drain pending jobs and revoke unused credentials.

## Failure behavior and limits

- **Signatures and polling:** Worker verifies GitHub HMAC before queuing routing metadata. The consumer signs `/jobs` with a fresh timestamp (5-minute freshness window). `202` with a matching pending receipt schedules a 60s poll; after 23 hours polls use the normal retry budget. Only `200` with a matching completion receipt ends polling.
- **Attempts and dead-lettering:** Three failed attempts (or one on model quota exhaustion) stop new claims, post a failure comment on the next poll and end polling. Unreported crashes count as one attempt when the 90s lease expires. Repeated failures move to `garmrr-failed` after 60 retries. Cloudflare Free keeps messages for 24 hours with 10,000 standard operations/day.
- **Ephemeral disk:** Render Free sleeps on idle and can lose local SQLite. The overview comment carries a hidden commit/command marker so redeliveries, commands, thread replies and the last reviewed commit recover from GitHub alone. What the agent remembers is lost with the disk. To keep it, use a paid plan with a persistent disk at `/data`. Dry runs post nothing, so a restart repeats model work.
- **Orphaned Sprites:** garmrr deletes Sprites on exit, expiry, startup and every minute while awake. For independent cleanup while Render is down, run `python -m garmrr.sandbox.sprites` with `SPRITES_TOKEN` on an external scheduler.

## Alerts

The Worker pings `/readyz` every 5 minutes from 20:00 to 08:00 UTC (noon–midnight Pacific in winter; edit `triggers.crons` in `src/worker/wrangler.jsonc`), using ~380 of Render's 750 free hours/month. Two consecutive misses send one alert; the next success sends recovery.

Any event landing in `garmrr-failed` alerts at any hour and is removed from that queue (retried every 15 minutes if alert delivery fails). Comment `/garmrr` on the PR to re-run it.

## Coordination and isolation

- **Leases:** Render calls the Worker's signed `/lease` endpoint for a 90s lease per installation/repo/PR, renewing every 20s and before publication. Completion receipts last 7 days.
- **Sandbox isolation:** The Sprite clones base and head with a read-only single-repo token (sent as a file, deleted and revoked before PR code runs), allows only `github.com` during clone and blocks network afterwards. A checkpoint saved after clone is restored before the next file read. Excluded files are deleted after clone—do not rely on `exclude` for confidentiality.
