// The review queue's API. It joins what GitHub shows the signed-in person with what garmrr is doing right now, and
// sends their reviews, comments and merges to GitHub under their name.
import {botName, finding, overview} from "./findings.mjs";
import {GitHub, GitHubError} from "./github.mjs";
import {arrange, gates, row} from "./sections.mjs";
import {ready, token} from "./session.mjs";

const WEEK = 7 * 86400_000, MOST_TEXT = 60_000;
const EVENTS = new Set(["APPROVE", "REQUEST_CHANGES", "COMMENT"]), METHODS = new Set(["MERGE", "SQUASH", "REBASE"]), SIDES = new Set(["LEFT", "RIGHT"]);
const MERGES = {CLEAN: null, UNSTABLE: null, HAS_HOOKS: null, UNKNOWN: "GitHub is still checking whether this can merge",
  BEHIND: "The branch is behind and has to be updated first", BLOCKED: "Branch protection blocks this merge", DIRTY: "Conflicts have to be solved first"};
const answer = (data, status = 200) => Response.json(data, {status, headers: {"Cache-Control": "no-store"}});
const refuse = (status, message) => { throw new GitHubError(status, message); };
const line = value => Number.isInteger(value) && value > 0;

async function live(env, installation, repo, number) {
  try {
    const owner = env.OWNERS.getByName(`${installation}:${repo.toLowerCase()}:${number}`);
    return await (await owner.fetch("https://owner.internal/", {method: "POST", body: JSON.stringify({action: "status"})})).json();
  } catch {
    return null;
  }
}

const readers = (bot, comments, status) => ({live: status, overview: overview(comments, bot),
  finding: thread => finding((thread.first ?? thread.comments).nodes[0], bot),
  conversation: thread => (thread.last ?? thread.comments).nodes.at(-1)?.author?.login});

async function queue(github, env) {
  const {repositories, left} = await github.repositories();
  const {viewer, nodes, refused} = await github.queue(repositories.map(r => r.id));
  const bot = botName(env), since = new Date(Date.now() - WEEK).toISOString();
  const pulls = await Promise.all(nodes.filter(Boolean).flatMap(repo => {
    const {installation} = repositories.find(r => r.name === repo.nameWithOwner) ?? {};
    return [
      ...repo.open.nodes.filter(Boolean).map(async pr => row({...pr, viewer: viewer.login}, repo.nameWithOwner,
        readers(bot, pr.comments.nodes, pr.isDraft ? null : await live(env, installation, repo.nameWithOwner, pr.number)))),
      ...repo.merged.nodes.filter(pr => pr?.mergedAt > since).map(pr => row({...pr, viewer: viewer.login}, repo.nameWithOwner, readers(bot, [], null)))];
  }));
  const more = nodes.filter(r => r && r.open.totalCount > r.open.nodes.length).map(r => r.nameWithOwner);
  return {viewer: {login: viewer.login, avatar: viewer.avatarUrl}, sections: arrange(pulls), repositories: repositories.map(r => r.name),
    left, more, checksHidden: refused.has("statusCheckRollup"), sample: env.SAMPLE === "true"};
}

const person = who => ({login: who?.login ?? "ghost", avatar: who?.avatarUrl ?? null, bot: who?.__typename === "Bot"});

async function pull(github, env, repo, number) {
  const [data, {repositories}] = await Promise.all([github.pull(repo, number), github.repositories()]);
  const files = await github.files(repo, number);
  const {viewer, repository, refused} = data, pr = repository.pullRequest, bot = botName(env);
  const {installation} = repositories.find(r => r.name.toLowerCase() === repo.toLowerCase()) ?? {};
  const read = readers(bot, pr.comments.nodes, await live(env, installation, repo, number));
  const summary = row({...pr, viewer: viewer.login}, repository.nameWithOwner, read);
  const viewed = new Map((pr.files?.nodes ?? []).map(f => [f.path, f.viewerViewedState === "VIEWED"]));
  const hidden = refused.has("statusCheckRollup") || refused.has("checks");
  const writes = ["ADMIN", "MAINTAIN", "WRITE"].includes(repository.viewerPermission);
  return {...summary, viewer: {login: viewer.login, avatar: viewer.avatarUrl}, id: pr.id, body: pr.bodyHTML, about: read.overview?.about ?? null, overview: read.overview?.url ?? null,
    gates: gates(summary, hidden), sample: env.SAMPLE === "true",
    merge: {method: repository.viewerDefaultMergeMethod, blocked: !writes ? "You cannot merge in this repository" : pr.isDraft ? "This is a draft" : MERGES[pr.mergeStateStatus] ?? null},
    checkList: (pr.checks?.contexts.nodes ?? []).map(c => ({name: c.name ?? c.context, state: c.conclusion ?? c.state ?? c.status, url: c.detailsUrl ?? c.targetUrl})),
    talk: [
      ...pr.comments.nodes.filter(c => c.url !== read.overview?.url).map(c => ({id: c.id, author: person(c.author), html: c.bodyHTML, at: c.createdAt, url: c.url})),
      ...pr.reviews.nodes.filter(r => r.state !== "PENDING" && (r.bodyHTML || r.state !== "COMMENTED")).map(r => ({id: r.id, author: person(r.author), html: r.bodyHTML, at: r.submittedAt, url: r.url, review: r.state}))
    ].sort((a, b) => a.at.localeCompare(b.at)),
    threads: pr.reviewThreads.nodes.map(t => ({id: t.id, path: t.path, line: t.subjectType === "FILE" ? null : t.line, was: t.originalLine, start: t.startLine, side: t.diffSide,
      resolved: t.isResolved, outdated: t.isOutdated, finding: read.finding(t), canReply: t.viewerCanReply, canResolve: t.isResolved ? t.viewerCanUnresolve : t.viewerCanResolve,
      comments: t.comments.nodes.map(c => ({id: c.databaseId, author: person(c.author), text: c.body.split("\n", 1)[0].slice(0, 140), html: c.bodyHTML, at: c.createdAt, url: c.url}))})),
    diffs: files.map(f => ({path: f.filename, was: f.previous_filename ?? null, status: f.status, additions: f.additions, deletions: f.deletions, patch: f.patch ?? null, viewed: viewed.get(f.filename) ?? false}))};
}

function text(value, needed = true) {
  const said = typeof value === "string" ? value.trim() : "";
  if (said.length > MOST_TEXT) refuse(422, "That is too long for GitHub");
  return said || (needed ? refuse(422, "Write something first") : "");
}

const inline = c => {
  if (typeof c?.path !== "string" || !line(c.line) || !SIDES.has(c.side)) refuse(422, "A comment needs a line in the diff");
  const range = line(c.start) && c.start < c.line ? {start_line: c.start, start_side: c.side} : {};
  return {path: c.path, line: c.line, side: c.side, body: text(c.body), ...range};
};

const actions = {
  async reviews(github, repo, number, {event, body, head, comments = []}) {
    if (!EVENTS.has(event) || !/^[0-9a-f]{40}$/.test(head) || !Array.isArray(comments) || comments.length > 100) refuse(400, "That is not a review");
    const said = text(body, event === "REQUEST_CHANGES" || (event === "COMMENT" && !comments.length));
    if (event === "APPROVE" && await github.head(repo, number) !== head) refuse(409, "New commits arrived while you were reading. Look at them before you approve");
    return github.review(repo, number, {commit_id: head, event, ...(said && {body: said}), comments: comments.map(inline)});
  },
  comments: (github, repo, number, {body}) => github.comment(repo, number, text(body)),
  replies: (github, repo, number, {comment, body}) => line(comment) ? github.reply(repo, number, comment, text(body)) : refuse(400, "Which comment?"),
  merge: (github, repo, number, {head, method}) => METHODS.has(method) && /^[0-9a-f]{40}$/.test(head) ?
    github.merge(repo, number, head, method.toLowerCase()) : refuse(400, "That is not a merge"),
  threads: (github, repo, number, {id, resolved}) => github.resolve(String(id), resolved === true),
  viewed: (github, repo, number, {id, path, viewed}) => github.view(String(id), String(path), viewed === true)
};

const PULL = /^\/api\/pulls\/([\w.-]+\/[\w.-]+)\/([1-9]\d{0,8})(?:\/([a-z]+))?$/;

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
