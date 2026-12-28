# Setup

Run everything on your machine with Docker (step 3), or on free hosting with [Render, Cloudflare and Fly Sprites](render.md). Both use the same code.

## 1. Register the GitHub App

1. Open [this prefilled form](https://github.com/settings/apps/new?name=garmrr&url=https://github.com/Sarthakischauhan/garmrr&public=false&webhook_active=true&pull_requests=write&contents=write&issues=write&checks=read&statuses=read&events[]=pull_request&events[]=issue_comment&events[]=pull_request_review_comment&events[]=pull_request_review_thread). Pick a unique name.
2. Fill in **Webhook URL** later (step 4); put any placeholder such as `https://example.com/webhook` for now.
3. **Webhook secret:** run `openssl rand -hex 32` and paste the result. Keep it for `WEBHOOK_SECRET`.
4. Check the form shows these, then create the app:

| Setting | Value |
| --- | --- |
| Pull requests | Read and write |
| Contents | Read and write. garmrr never writes code: GitHub asks for this before an app may resolve a review conversation |
| Issues | Read and write |
| Checks, Commit statuses | Read-only, for the [review queue](queue.md) |
| Metadata | Read (mandatory) |
| Events | Pull request, Issue comment, Pull request review comment, Pull request review thread |

5. On the app page note the **App ID** and the **slug** in the public link. `BOT_LOGIN` is `<slug>[bot]`, which is `garmrr[bot]` for the `garmrr` app.
6. Under **Display information**, upload `assets/garmrr-512.png` as the logo and set the badge background to `#6D3FD9`.
7. **Generate a private key** and save the downloaded file as `app.pem` in the root of this repository.
8. **Install App** on the repositories to review.

## 2. Model key

Edit [runs.yaml](../src/garmrr/agent/runs.yaml) or set `GARMRR_RUN_CONFIG` to a trusted YAML file. Restart after editing. Keep keys in `.env`. Set both provider and model together. For example, to spend more reasoning on reviews, edit the existing defaults.

```yaml
defaults:
  provider: openai
  model: gpt-5.4-mini
  reasoning_effort: high
```

Use `null` to leave effort to the provider. Symphony receives the selected effort directly, so choose a level your model supports. One model does everything on a pull request. `REVIEW_MODEL` goes before the YAML defaults and uses `provider:model`.

| Model | Key |
| --- | --- |
| `openai:gpt-5.4-mini` (default) | `OPENAI_API_KEY` |
| `anthropic:claude-sonnet-5-5` | `ANTHROPIC_API_KEY` |
| `vercel:openai/gpt-5.4-mini` | `AI_GATEWAY_API_KEY` |

### Vercel AI Gateway

Set `AI_GATEWAY_API_KEY` in .env. Symphony also accepts `VERCEL_AI_GATEWAY_API_KEY`. For gateway-only reviews, remove any direct `REVIEW_MODEL` and edit the existing defaults in runs.yaml.

```yaml
defaults:
  provider: vercel
  model: openai/gpt-5.4-mini
  reasoning_effort: medium
```

Use the gateway's vendor/model ID.

## 3. Run on your machine with Docker

Only the sandboxes run elsewhere, on Fly.

| Container | Stands in for | What it does |
| --- | --- | --- |
| `edge` | Cloudflare | The same Worker, Queue and Durable Object, in Cloudflare's local runtime |
| `garmrr` | Render | Runs reviews and creates a Fly Sprite for each PR |
| `tunnel` | A public address | Gives GitHub a temporary HTTPS URL that reaches `edge` |

1. Save the app key as `app.pem` in the root of this repository and copy `.env.example` to `.env`.
2. Fill in `APP_ID`, `BOT_LOGIN`, `INSTALLATION_ID`, `WEBHOOK_SECRET`, `QUEUE_SECRET`, `SPRITES_TOKEN` and your model key. Create the Fly token as described in [step 1 of the hosted guide](render.md#1-prepare-credentials).
3. Build the images and test the sandbox on Fly:

```sh
docker compose build
docker compose run --rm --no-deps garmrr garmrr sandbox-check
```

4. Start everything and find the public address:

```sh
docker compose up -d
docker compose logs tunnel | grep trycloudflare.com
```

Your webhook URL is that address plus `/webhook`. It changes whenever the tunnel restarts, so update the app each time. Follow a review with `docker compose logs -f garmrr`, and stop with `docker compose down`.

The queue lives in memory, so events still waiting are lost when `edge` restarts. Comment `/garmrr` to run them again. Leases and finished events are kept in a volume. Do not run this and Render for the same GitHub App at once, because the app has only one webhook URL.

### Without Fly

[`local/run.sh`](../local/README.md) switches between sandboxes on Fly and in your own Docker, and tries one pull request without posting.

## 4. Connect the webhook

In the app settings set **Webhook URL** to the address from step 3 and save. Under **Advanced**, the ping delivery should show `204`.

## 5. First review

1. Open or push to a PR on an installed repository.
2. Check the logs for `findings dry run`. The queue is polled about once a minute.
3. Set `PUBLISH=true` in `.env`, run `docker compose up -d` and comment `/garmrr`.

To see every pull request in one place, set up the [review queue](queue.md#set-up).

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Deliveries show `401` | `WEBHOOK_SECRET` differs from the app's secret |
| Event accepted but no review | Logs for `HTTPStatusError`: app not installed on the repo, or missing permission |
| "GitHub did not let Garmr resolve this conversation" | Set Contents to Read and write in the app settings, then accept the new permission under the app's installation |
| Review says patch-only | `REPO_TOOLS=true` and Contents read permission |
| Agent errors | Model key and `REVIEW_MODEL` match |
