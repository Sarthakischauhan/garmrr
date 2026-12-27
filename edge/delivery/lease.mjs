// Lets garmrr claim, renew and give back the lease of a pull request.
import {verify} from "./signature.mjs";

const reply = status => new Response(null, {status});

export async function lease(request, env) {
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
