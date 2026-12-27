// Lets garmrr claim, renew and give back the lease of a pull request, and read and add to its log while it holds it.
import {verify} from "./signature.mjs";

const SMALL = 2048, LARGE = 1_900_000;
const actions = new Set(["claim", "renew", "finish", "release", "recall", "remember"]);
const reply = status => new Response(null, {status});

export async function lease(request, env) {
  const signature = request.headers.get("X-Garmrr-Lease");
  if (!env.QUEUE_SECRET || request.method !== "POST" || !signature) return reply(401);
  if (Number(request.headers.get("Content-Length")) > LARGE) return reply(413);
  const raw = await request.arrayBuffer();
  if (raw.byteLength > LARGE) return reply(413);
  const body = new TextDecoder().decode(raw);
  if (!await verify(env.QUEUE_SECRET, signature, "lease:" + body)) return reply(401);
  let message;
  try { message = JSON.parse(body); } catch { return reply(raw.byteLength > SMALL ? 413 : 400); }
  if (raw.byteLength > SMALL && message?.action !== "remember") return reply(413);
  if (typeof message?.scope !== "string" || !message.scope || message.scope.length > 256 ||
      !Number.isInteger(message.timestamp) || Math.abs(Date.now() / 1000 - message.timestamp) > 30 ||
      !actions.has(message.action) ||
      message.action === "remember" && (typeof message.entry !== "string" || !Number.isInteger(message.part))) return reply(400);
  return env.OWNERS.getByName(message.scope).fetch("https://owner.internal/", {method: "POST", body});
}
