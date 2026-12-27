// Takes a webhook from GitHub, keeps only what garmrr needs to find the pull request, and puts it on the Queue.
import {note} from "./owner.mjs";
import {verify} from "./signature.mjs";

const events = new Set(["pull_request", "issue_comment", "pull_request_review_comment", "pull_request_review_thread"]);
const reply = status => new Response(null, {status});

export async function webhook(request, env) {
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
      in_reply_to_id: c.in_reply_to_id, body: (c.body || "").trim().slice(0, 24),
      type: /@garmrr/i.test(c.body || "") ? "question" : "comment"}
  };
  await env.REVIEWS.send({delivery, event, payload}, {delaySeconds: event === "pull_request" ? 10 : 0});
  await note(env, "queue", {delivery, event, payload});
  return reply(202);
}
