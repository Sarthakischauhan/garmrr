// The review queue's API. It joins what GitHub shows the signed-in person with what garmrr is doing right now.
import {actions} from "./actions.mjs";
import {GitHub, GitHubError} from "./github.mjs";
import {pull} from "./pull.mjs";
import {queue} from "./queue.mjs";
import {ready, token} from "./session.mjs";

const PULL = /^\/api\/pulls\/([\w.-]+\/[\w.-]+)\/([1-9]\d{0,8})(?:\/([a-z]+))?$/;
const answer = (data, status = 200) => Response.json(data, {status, headers: {"Cache-Control": "no-store"}});

async function run(request, env, url, github) {
  if (request.method === "GET" && url.pathname === "/api/queue") return answer(await queue(github, env));
  const [, repo, number, action] = PULL.exec(url.pathname) ?? [];
  if (repo && !action && request.method === "GET") return answer(await pull(github, env, repo, Number(number)));
  if (!Object.hasOwn(actions, action ?? "") || request.method !== "POST") return answer({error: "Not found"}, 404);
  if (request.headers.get("Origin") !== url.origin) return answer({error: "This has to come from the review queue"}, 403);
  if (Number(request.headers.get("Content-Length")) > 1_000_000) return answer({error: "That is too long"}, 413);
  const body = await request.json().catch(() => null);
  if (!body || typeof body !== "object") return answer({error: "That is not JSON"}, 400);
  await actions[action](github, repo, Number(number), body);
  return answer({done: true});
}

export async function api(request, env) {
  if (!ready(env)) return answer({error: "Sign-in is not set up", setup: true}, 503);
  const person = await token(request, env);
  if (!person) return answer({error: "Sign in first"}, 401);
  try {
    return await run(request, env, new URL(request.url), new GitHub(env, person));
  } catch (error) {
    if (error instanceof GitHubError) return answer({error: error.message}, error.status === 401 ? 401 : error.status < 500 && error.status >= 400 ? error.status : 502);
    console.warn("Review queue failed", error?.name);
    return answer({error: "GitHub took too long to answer"}, 504);
  }
}
