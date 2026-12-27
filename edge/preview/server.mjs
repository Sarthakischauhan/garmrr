// The review queue on your machine with sample data: node edge/preview/server.mjs
// It runs the real Worker and the real lease object. Only GitHub is played, by github.mjs, so approving and merging change nothing outside.
import {readFile} from "node:fs/promises";
import {createServer} from "node:http";
import {extname, join, normalize} from "node:path";
import {fileURLToPath} from "node:url";
import {ReviewOwner} from "../delivery/owner.mjs";
import worker from "../worker.mjs";
import {play} from "./github.mjs";
import {LIVE, PULLS} from "./pulls.mjs";

const APP = fileURLToPath(new URL("../app/", import.meta.url));
const TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript", ".mjs": "text/javascript", ".svg": "image/svg+xml"};

export function memory() {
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

async function asset(pathname) {
  const file = join(APP, normalize(pathname));
  try {
    if (!file.startsWith(APP) || !extname(file)) throw Error("no such file");
    return new Response(await readFile(file), {headers: {"Content-Type": TYPES[extname(file)] ?? "text/plain"}});
  } catch {
    return new Response(await readFile(join(APP, "index.html")), {headers: {"Content-Type": "text/html"}});
  }
}

export async function preview(port, github = play(PULLS)) {
  const origin = "http://localhost:" + port;
  const env = {GITHUB_CLIENT_ID: "sample", GITHUB_CLIENT_SECRET: "sample", SESSION_SECRET: crypto.randomUUID(), SAMPLE: "true",
    GITHUB_URL: origin + "/github", GITHUB_API_URL: origin + "/github", OWNERS: owners()};
  for (const {scope, ...message} of LIVE) await env.OWNERS.getByName(scope).fetch("https://owner.internal/", {method: "POST", body: JSON.stringify(message)});
  const policy = (await readFile(join(APP, "_headers"), "utf8")).match(/Content-Security-Policy: (.+)/)[1];
  const real = globalThis.fetch;
  globalThis.fetch = (url, init) => String(url).startsWith(origin + "/") ? github(new Request(url, init)) : real(url, init);
  const server = createServer(async (req, res) => {
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = chunks.length ? Buffer.concat(chunks) : undefined;
    const request = new Request(origin + req.url, {method: req.method, headers: req.headers, body});
    const {pathname} = new URL(request.url);
    const answer = pathname.startsWith("/github/") || pathname.startsWith("/login/") ? await github(request) :
      /^\/(api|auth|chips)\//.test(pathname) ? await worker.fetch(request, env) : await asset(pathname);
    for (const [name, value] of answer.headers) if (name !== "set-cookie") res.setHeader(name, value);
    if (answer.headers.getSetCookie().length) res.setHeader("Set-Cookie", answer.headers.getSetCookie());
    res.setHeader("Content-Security-Policy", policy);
    res.writeHead(answer.status).end(Buffer.from(await answer.arrayBuffer()));
  });
  await new Promise(done => server.listen(port, "127.0.0.1", done));
  return {origin, env, close: () => { globalThis.fetch = real; server.close(); }};
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const {origin} = await preview(Number(process.env.PORT) || 8788);
  console.log(`The review queue is at ${origin}`);
}
