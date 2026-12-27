// The real Worker and lease object on sample data, to visit without a server. Only GitHub is played, by github.mjs.
import {ReviewOwner} from "../delivery/owner.mjs";
import worker from "../worker.mjs";
import {play} from "./github.mjs";
import {PULLS} from "./pulls.mjs";

export const SITE = "https://queue.example";

function memory() {
  const rows = new Map();
  const storage = {transaction: fn => fn(storage), get: async key => rows.get(key), put: async (key, value) => void rows.set(key, value),
    delete: async key => rows.delete(key), getAlarm: async () => 1, setAlarm: async () => {},
    list: async ({prefix = ""} = {}) => new Map([...rows].filter(([key]) => key.startsWith(prefix)))};
  return storage;
}

export function owners() {
  const all = new Map();
  return {getByName(scope) {
    if (!all.has(scope)) all.set(scope, new ReviewOwner({storage: memory()}));
    return {fetch: (url, init) => all.get(scope).fetch(new Request(url, init))};
  }};
}

export function start(t, more = {}) {
  const github = play(structuredClone(PULLS));
  t.mock.method(globalThis, "fetch", (url, init) => github(new Request(url, init)));
  const env = {GITHUB_CLIENT_ID: "id", GITHUB_CLIENT_SECRET: "secret", SESSION_SECRET: "s".repeat(32), GITHUB_URL: "https://github.example",
    GITHUB_API_URL: "https://github.example", OWNERS: owners(), WEBHOOK_SECRET: "github", QUEUE_SECRET: "queue", BACKEND_URL: "https://backend.example",
    REVIEWS: {send: async () => {}}, ...more};
  const visit = (path, {cookie, body, origin = SITE, method = body ? "POST" : "GET"} = {}) => worker.fetch(new Request(SITE + path, {
    method, redirect: "manual", ...(body && {body: JSON.stringify(body)}), headers: {...(cookie && {Cookie: cookie}), ...(origin && {Origin: origin})}}), env);
  const own = (scope, message) => env.OWNERS.getByName(scope).fetch("https://owner.internal/", {method: "POST", body: JSON.stringify(message)}).then(r => r.json());
  return {env, github, visit, own};
}

export const cookies = res => res.headers.getSetCookie().map(c => c.split(";")[0]).filter(c => !c.endsWith("="));

export async function signIn({visit}, to = "/") {
  const begun = await visit("/auth/login?to=" + encodeURIComponent(to));
  const state = new URL(begun.headers.get("Location")).searchParams.get("state");
  const done = await visit(`/auth/callback?code=sample&state=${state}`, {cookie: cookies(begun)[0]});
  return {cookie: cookies(done)[0], done, begun};
}
