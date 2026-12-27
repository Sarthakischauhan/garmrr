// Hands queued events to garmrr, and raises the alarm for the ones it gave up on.
import {alert} from "./health.mjs";
import {note} from "./owner.mjs";
import {sign} from "./signature.mjs";

export async function deliver(batch, env) {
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
}

export async function lost(batch, env) {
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
