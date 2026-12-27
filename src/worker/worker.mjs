// Where every request, queued event and cron tick enters. What happens to them is in delivery/ and api/.
import {api} from "./api/routes.mjs";
import {auth} from "./api/session.mjs";
import {chip} from "./chips.mjs";
import {deliver, lost} from "./delivery/deliver.mjs";
import {Health, ping} from "./delivery/health.mjs";
import {lease} from "./delivery/lease.mjs";
import {ReviewOwner} from "./delivery/owner.mjs";
import {webhook} from "./delivery/webhook.mjs";

export {Health, ReviewOwner};

const routes = {"/webhook": webhook, "/lease": lease};

export default {
  async fetch(request, env) {
    const {pathname} = new URL(request.url);
    if (pathname.startsWith("/chips/")) return chip(pathname);
    if (pathname.startsWith("/api/")) return api(request, env);
    if (pathname.startsWith("/auth/")) return auth(request, env);
    const route = routes[pathname];
    return route ? route(request, env) : new Response(null, {status: 404});
  },

  async scheduled(controller, env) {
    const body = JSON.stringify({up: await ping(env)});
    await env.HEALTH.getByName("garmrr").fetch("https://health.internal/", {method: "POST", body});
  },

  queue: (batch, env) => batch.queue === "garmrr-failed" ? lost(batch, env) : deliver(batch, env),
};
