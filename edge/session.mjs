// Signs people in with GitHub, through the user authorization of the same GitHub App. What they do in the
// review queue then happens under their own name and with their own access. The token stays in an encrypted,
// HttpOnly cookie, so nothing about a person is stored here.
const encoder = new TextEncoder();
const HOURS_8 = 8 * 3600;

const base64 = bytes => btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const unbase64 = text => Uint8Array.from(atob(text.replaceAll("-", "+").replaceAll("_", "/")), c => c.charCodeAt(0));
const digest = async text => new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(text)));
const random = () => base64(crypto.getRandomValues(new Uint8Array(32)));

export const ready = env => Boolean(env.GITHUB_CLIENT_ID && env.GITHUB_CLIENT_SECRET && env.SESSION_SECRET?.length >= 32);
const key = async env => crypto.subtle.importKey("raw", await digest("garmrr-session:" + env.SESSION_SECRET), "AES-GCM", false, ["encrypt", "decrypt"]);

async function seal(env, use, value) {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const data = await crypto.subtle.encrypt({name: "AES-GCM", iv, additionalData: encoder.encode(use)},
    await key(env), encoder.encode(JSON.stringify(value)));
  return base64(new Uint8Array([...iv, ...new Uint8Array(data)]));
}

async function open(env, use, sealed) {
  try {
    const bytes = unbase64(sealed);
    const data = await crypto.subtle.decrypt({name: "AES-GCM", iv: bytes.slice(0, 12), additionalData: encoder.encode(use)},
      await key(env), bytes.slice(12));
    const value = JSON.parse(new TextDecoder().decode(data));
    return value.until > Date.now() ? value : null;
  } catch {
    return null;
  }
}

const named = (url, use) => (url.protocol === "https:" ? "__Host-" : "") + "garmrr-" + use;

function read(request, use) {
  const name = named(new URL(request.url), use) + "=";
  const found = (request.headers.get("Cookie") ?? "").split("; ").find(part => part.startsWith(name));
  return found?.slice(name.length);
}

function cookie(url, use, value, seconds) {
  const secure = url.protocol === "https:" ? "; Secure" : "";
  return `${named(url, use)}=${value}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${seconds}${secure}`;
}

// Only a path on this site, so that a link to sign in can never lead away from it.
function local(to, url) {
  try {
    const target = new URL(to, url.origin);
    return target.origin === url.origin && !target.pathname.startsWith("/auth/") ? target.pathname + target.search : "/";
  } catch {
    return "/";
  }
}

function go(to, ...cookies) {
  const headers = new Headers({Location: to, "Cache-Control": "no-store"});
  for (const value of cookies) headers.append("Set-Cookie", value);
  return new Response(null, {status: 302, headers});
}

export async function token(request, env) {
  const sealed = read(request, "session");
  return sealed && ready(env) ? (await open(env, "session", sealed))?.token ?? null : null;
}

async function login(url, env) {
  const state = random(), verifier = random(), minutes10 = 600;
  const sealed = await seal(env, "login", {state, verifier, to: local(url.searchParams.get("to") ?? "/", url), until: Date.now() + minutes10 * 1000});
  const github = new URL("/login/oauth/authorize", env.GITHUB_URL || "https://github.com");
  github.search = new URLSearchParams({client_id: env.GITHUB_CLIENT_ID, redirect_uri: url.origin + "/auth/callback", state,
    code_challenge: base64(await digest(verifier)), code_challenge_method: "S256"});
  return go(github.href, cookie(url, "login", sealed, minutes10));
}

async function callback(request, url, env) {
  const started = await open(env, "login", read(request, "login") ?? "");
  const code = url.searchParams.get("code");
  const failed = go("/?sign-in=failed", cookie(url, "login", "", 0));
  if (!started || !code || started.state !== url.searchParams.get("state")) return failed;
  const res = await fetch(new URL("/login/oauth/access_token", env.GITHUB_URL || "https://github.com"), {
    method: "POST", headers: {Accept: "application/json", "Content-Type": "application/json", "User-Agent": "garmrr"},
    body: JSON.stringify({client_id: env.GITHUB_CLIENT_ID, client_secret: env.GITHUB_CLIENT_SECRET, code,
      redirect_uri: url.origin + "/auth/callback", code_verifier: started.verifier})});
  const answer = res.ok ? await res.json() : {};
  if (!answer.access_token) {
    console.warn("Sign-in refused", answer.error ?? res.status);
    return failed;
  }
  const seconds = Math.min(answer.expires_in ?? HOURS_8, HOURS_8);
  const sealed = await seal(env, "session", {token: answer.access_token, until: Date.now() + seconds * 1000});
  return go(started.to, cookie(url, "session", sealed, seconds), cookie(url, "login", "", 0));
}

export async function auth(request, env) {
  const url = new URL(request.url);
  if (url.pathname === "/auth/logout" && request.method === "POST" && request.headers.get("Origin") === url.origin)
    return new Response(null, {status: 204, headers: {"Set-Cookie": cookie(url, "session", "", 0)}});
  if (request.method !== "GET") return new Response(null, {status: 405});
  if (!ready(env)) return go("/");
  if (url.pathname === "/auth/login") return login(url, env);
  if (url.pathname === "/auth/callback") return callback(request, url, env);
  return new Response(null, {status: 404});
}
