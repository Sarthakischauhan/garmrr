import {chip} from "./chips.mjs";
import {alert, Health, ping} from "./health.mjs";
import {ReviewOwner} from "./owner.mjs";
import {api} from "./queue.mjs";
import {auth} from "./session.mjs";
import {sign, verify} from "./signature.mjs";

export {Health, ReviewOwner};

const events = new Set(["pull_request", "issue_comment", "pull_request_review_comment", "pull_request_review_thread"]);
const reply = status => new Response(null, {status});
const reviewed = new Set(["opened", "reopened", "synchronize", "ready_for_review"]);

function asksForReview({event, payload}) {
  if (event === "pull_request") return reviewed.has(payload.action);
  return payload.action === "created" && /^[/@]garmrr?\b/i.test(payload.comment?.body ?? "");
}

// Tells the pull request's owner what waits in the Queue. Only the review queue page reads it, so it never fails an event.
async function note(env, action, {delivery, event, payload}) {
  const target = payload.pull_request ?? payload.issue;
  if (!target || !asksForReview({event, payload})) return;
  const scope = `${payload.installation.id}:${payload.repository.full_name.toLowerCase()}:${target.number}`;
  try {
    await env.OWNERS.getByName(scope).fetch("https://owner.internal/", {
      method: "POST", body: JSON.stringify({action, delivery, sha: target.head?.sha})});
  } catch {
    console.warn("Queue status not saved");
  }
}

async function webhook(request, env) {
  if (request.method !== "POST") return reply(405);
  if (!env.WEBHOOK_SECRET || !env.BACKEND_URL) return reply(503);
  const signature = request.headers.get("X-Hub-Signature-256") || "";
  if (!signature.startsWith("sha256=")) return reply(401);
  if (Number(request.headers.get("content-length")) > 26_000_000) return reply(413);
  const body = await request.arrayBuffer();
  if (body.byteLength > 26_000_000) return reply(413);
  if (!await verify(env.WEBHOOK_SECRET, signature.slice(7), body)) return reply(401);
  const event = request.headers.get("X-GitHub-Event");
  if (!events.has(event)) return reply(204);
  if (!env.QUEUE_SECRET || env.QUEUE_SECRET === env.WEBHOOK_SECRET) return reply(503);
  const delivery = request.headers.get("X-GitHub-Delivery");
  if (!delivery) return reply(400);
  let data;
  try { data = JSON.parse(new TextDecoder().decode(body)); } catch { return reply(400); }
  if (!data?.installation?.id || !data?.repository?.full_name) return reply(204);
  const c = data.comment;
  if (c?.user?.type === "Bot") return reply(204);
  if (event === "pull_request_review_thread" && data.sender?.type === "Bot") return reply(204);
  const payload = {
    action: data.action, repository: {full_name: data.repository.full_name},
    installation: {id: data.installation.id},
    pull_request: data.pull_request && {number: data.pull_request.number, head: {sha: data.pull_request.head?.sha}},
    issue: data.issue && {number: data.issue.number, ...(data.issue.pull_request ? {pull_request: {}} : {})},
    comment: c && {user: {type: c.user?.type}, author_association: c.author_association,
      in_reply_to_id: c.in_reply_to_id, body: (c.body || "").trim().slice(0, 24)}
  };
  await env.REVIEWS.send({delivery, event, payload}, {delaySeconds: event === "pull_request" ? 10 : 0});
  await note(env, "queue", {delivery, event, payload});
  return reply(202);
}

async function lease(request, env) {
  const signature = request.headers.get("X-Garmrr-Lease");
  if (!env.QUEUE_SECRET || request.method !== "POST" || !signature) return reply(401);
  if (Number(request.headers.get("Content-Length")) > 2048) return reply(413);
  const raw = await request.arrayBuffer();
  if (raw.byteLength > 2048) return reply(413);
  const body = new TextDecoder().decode(raw);
  if (!await verify(env.QUEUE_SECRET, signature, "lease:" + body)) return reply(401);
  let message;
  try { message = JSON.parse(body); } catch { return reply(400); }
  if (typeof message?.scope !== "string" || !message.scope || message.scope.length > 256 ||
      !Number.isInteger(message.timestamp) || Math.abs(Date.now() / 1000 - message.timestamp) > 30 ||
      !["claim", "renew", "finish", "release"].includes(message.action)) return reply(400);
  return env.OWNERS.getByName(message.scope).fetch("https://owner.internal/", {method: "POST", body});
}

async function lost(batch, env) {
  for (const msg of batch.messages) {
    const {delivery, payload} = msg.body;
    const number = (payload.pull_request ?? payload.issue)?.number;
    try {
      await alert(env, `Garmrr gave up on ${payload.repository.full_name}#${number}. Comment /garmrr there to try again. GitHub delivery: ${delivery}`);
      await note(env, "drop", msg.body);
      msg.ack();
    } catch {
      msg.retry({delaySeconds: 900});
    }
  }
}

const routes = {"/webhook": webhook, "/lease": lease};

export default {
  async fetch(request, env) {
    const {pathname} = new URL(request.url);
    if (pathname.startsWith("/chips/")) return chip(pathname);
    if (pathname.startsWith("/api/")) return api(request, env);
    if (pathname.startsWith("/auth/")) return auth(request, env);
    const route = routes[pathname];
    return route ? route(request, env) : reply(404);
  },

  async scheduled(controller, env) {
    const body = JSON.stringify({up: await ping(env)});
    await env.HEALTH.getByName("garmrr").fetch("https://health.internal/", {method: "POST", body});
  },

  async queue(batch, env) {
    if (batch.queue === "garmrr-failed") return lost(batch, env);
    for (const msg of batch.messages) {
      try {
        const origin = new URL(env.BACKEND_URL);
        if ((origin.protocol !== "https:" && !/^[a-z][a-z0-9_-]*$/.test(origin.hostname)) || !env.QUEUE_SECRET) throw Error("missing configuration");
        const body = JSON.stringify({...msg.body, timestamp: Math.floor(Date.now() / 1000)});
        const res = await fetch(new URL("/jobs", origin), {
          method: "POST", body, redirect: "manual",
          headers: {"Content-Type": "application/json", "X-Garmrr-Signature": "sha256=" + await sign(env.QUEUE_SECRET, body)}
        });
        if (res.status === 200 && res.headers.get("X-Garmrr-Done") === msg.body.delivery) {
          await note(env, "drop", msg.body);
          msg.ack();
          continue;
        }
        if (res.status === 202 && res.headers.get("X-Garmrr-Pending") === msg.body.delivery) {
          const first = msg.body.queuedAt ?? msg.timestamp?.getTime() ?? Date.now();
          if (Date.now() - first < 23 * 3600_000) {
            await env.REVIEWS.send({...msg.body, queuedAt: first}, {delaySeconds: 60});
            msg.ack();
            continue;
          }
        }
        if (res.status !== 202) console.warn("Review delivery pending", res.status);
      } catch {
        console.warn("Review service unavailable");
      }
      msg.retry({delaySeconds: 60});
    }
  },
};
