import assert from "node:assert/strict";
import {createHmac} from "node:crypto";
import test from "node:test";
import {rows} from "../app/files/patch.mjs";
import {usePull} from "../app/data/pull.mjs";
import {h, render} from "../app/vendor/preact.mjs";
import {play} from "../preview/github.mjs";
import {PULLS} from "../preview/pulls.mjs";
import {owners} from "../preview/server.mjs";
import worker from "../worker.mjs";

const SITE = "https://queue.example";

function start(t, more = {}) {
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

const cookies = res => res.headers.getSetCookie().map(c => c.split(";")[0]).filter(c => !c.endsWith("="));

async function signIn({visit}, to = "/") {
  const begun = await visit("/auth/login?to=" + encodeURIComponent(to));
  const state = new URL(begun.headers.get("Location")).searchParams.get("state");
  const done = await visit(`/auth/callback?code=sample&state=${state}`, {cookie: cookies(begun)[0]});
  return {cookie: cookies(done)[0], done, begun};
}

const all = async ({visit}, cookie) => (await (await visit("/api/queue", {cookie})).json()).sections;
const find = (sections, number) => sections.flatMap(s => s.pulls).find(p => p.number === number);

test("each pull request waits with the person who moves next, and says why", async t => {
  const site = start(t), {cookie} = await signIn(site);
  const seen = Object.fromEntries((await all(site, cookie)).map(s => [s.id, s.pulls.map(p => [p.number, p.why])]));
  assert.deepEqual(seen, {
    review: [[398, "New commits since your review"], [412, "Asked for your review"], [230, "Asked for your review"]],
    returned: [[409, "1 open finding from garmrr, 1 check failed"]],
    ready: [[226, "Approved by maya-lindqvist and garmrr"]],
    waiting: [[415, "Waiting for devon-abara and maya-lindqvist"]],
    author: [[221, "devon-abara asked for changes"]], drafts: [[401, null]], merged: [[219, null], [396, null]]});
});

test("signing in needs the browser that started it and never leaves the site", async t => {
  const site = start(t);
  const {begun, done, cookie} = await signIn(site, "/kennel/harbor/pull/412");
  const asked = new URL(begun.headers.get("Location"));
  assert.equal(asked.searchParams.get("redirect_uri"), SITE + "/auth/callback");
  assert.equal(asked.searchParams.get("code_challenge_method"), "S256");
  assert.equal(done.headers.get("Location"), "/kennel/harbor/pull/412");
  assert.match(done.headers.getSetCookie()[0], /^__Host-garmrr-session=.*HttpOnly; SameSite=Lax; Max-Age=28800; Secure$/);
  assert.ok(!cookie.includes("ghu_sample"));
  for (const to of ["https://evil.example/", "//evil.example", "/\\evil.example", "/auth/login"])
    assert.equal((await signIn(site, to)).done.headers.get("Location"), "/", to);
  const state = asked.searchParams.get("state");
  for (const [path, held] of [[`/auth/callback?code=sample&state=${state}`], ["/auth/callback?code=sample&state=other", cookies(begun)[0]], [`/auth/callback?code=wrong&state=${state}`, cookies(begun)[0]]]) {
    const res = await site.visit(path, {cookie: held});
    assert.equal(res.headers.get("Location"), "/?sign-in=failed");
    assert.deepEqual(cookies(res), []);
  }
  assert.equal((await site.visit("/api/queue")).status, 401);
  assert.equal((await site.visit("/api/queue", {cookie: cookie.slice(0, -4) + "AAAA"})).status, 401);
  assert.equal((await site.visit("/api/queue", {cookie: cookies(begun)[0].replace("-login=", "-session=")})).status, 401);
});

test("without the sign-in settings the queue says so and stays closed", async t => {
  for (const more of [{GITHUB_CLIENT_SECRET: undefined}, {SESSION_SECRET: "short"}]) {
    const res = await start(t, more).visit("/api/queue");
    assert.equal(res.status, 503);
    assert.equal((await res.json()).setup, true);
    t.mock.restoreAll();
  }
});

test("an approval goes to GitHub as the person, for the commit they read", async t => {
  const site = start(t), {cookie} = await signIn(site), root = "/api/pulls/kennel/harbor/412";
  const {head} = await (await site.visit(root, {cookie})).json();
  const send = (action, body, more) => site.visit(`${root}/${action}`, {cookie, body, ...more});
  assert.equal((await send("reviews", {event: "APPROVE", head: "a".repeat(40)})).status, 409);
  assert.equal((await send("reviews", {event: "REQUEST_CHANGES", head, body: " "})).status, 422);
  assert.equal((await send("reviews", {event: "MERGE", head})).status, 400);
  assert.equal((await send("reviews", {event: "APPROVE", head}, {origin: "https://evil.example"})).status, 403);
  assert.equal((await send("reviews", {event: "APPROVE", head}, {origin: null})).status, 403);
  assert.equal((await send("reviews", {event: "APPROVE", head, comments: [{path: "a.py", line: 0, side: "RIGHT", body: "x"}]})).status, 422);
  assert.equal(site.github.calls.filter(c => c.path.endsWith("/reviews")).length, 0);

  const comments = [{path: "payments/refunds.py", line: 30, start: 28, side: "RIGHT", body: "Needs a test"}, {path: "payments/ledger.py", line: 10, side: "LEFT", body: "Why?"}];
  assert.equal((await send("reviews", {event: "APPROVE", head, body: "Good", comments})).status, 200);
  assert.deepEqual(site.github.calls.at(-1).body, {commit_id: head, event: "APPROVE", body: "Good", comments: [
    {path: "payments/refunds.py", line: 30, side: "RIGHT", body: "Needs a test", start_line: 28, start_side: "RIGHT"}, {path: "payments/ledger.py", line: 10, side: "LEFT", body: "Why?"}]});
  assert.equal((await (await site.visit(root, {cookie})).json()).gates.find(g => g.id === "review").detail, "Approved by robin");

  const mine = "/api/pulls/kennel/lantern/226";
  const refused = await site.visit(mine + "/reviews", {cookie, body: {event: "APPROVE", head: (await (await site.visit(mine, {cookie})).json()).head}});
  assert.equal(refused.status, 422);
  assert.match((await refused.json()).error, /your own pull request/);
});

test("comments, replies, resolving, viewed files and the merge reach GitHub", async t => {
  const site = start(t), {cookie} = await signIn(site), root = "/api/pulls/kennel/harbor/412";
  const look = async () => (await site.visit(root, {cookie})).json();
  const send = async (action, body) => (await site.visit(`${root}/${action}`, {cookie, body})).status;
  const pr = await look(), found = pr.threads.find(t => t.finding?.severity === "high");
  assert.deepEqual([found.finding.title, found.finding.reproduced, found.finding.model, found.line], ["A second partial refund is silently skipped", true, "gpt-5.4-mini", 26]);
  assert.equal(await send("replies", {comment: found.comments[0].id, body: "On it"}), 200);
  assert.equal(await send("threads", {id: found.id, resolved: true}), 200);
  assert.equal(await send("comments", {body: "/garmrr"}), 200);
  assert.equal(await send("comments", {body: ""}), 422);
  assert.equal(await send("viewed", {id: pr.id, path: "payments/ledger.py", viewed: true}), 200);
  const after = await look();
  assert.deepEqual(after.findings, {high: 0, medium: 1, other: 0});
  assert.equal(after.threads.find(t => t.id === found.id).comments.at(-1).author.login, "robin");
  assert.deepEqual(after.diffs.map(f => f.viewed), [false, true, false]);
  assert.equal(await send("merge", {head: "b".repeat(40), method: "SQUASH"}), 409);
  assert.equal(await send("merge", {head: pr.head, method: "FORCE"}), 400);
  assert.equal(await send("merge", {head: pr.head, method: "SQUASH"}), 200);
  assert.deepEqual(site.github.calls.at(-1), {method: "PUT", path: "/repos/kennel/harbor/pulls/412/merge", body: {sha: pr.head, merge_method: "squash"}});
  assert.equal((await site.visit("/api/pulls/kennel/other/1", {cookie})).status, 404);
  assert.equal((await site.visit(root + "/delete", {cookie, body: {}})).status, 404);
});

async function openPull(t, site, cookie, here) {
  const github = globalThis.fetch, parent = {childNodes: []}, said = [], sent = [];
  t.mock.method(globalThis, "fetch", (url, init) => {
    if (!String(url).startsWith("/api/")) return github(url, init);
    if (init?.body) sent.push(JSON.parse(init.body));
    return site.visit(url, {cookie, body: init?.body && JSON.parse(init.body)});
  });
  t.mock.timers.enable({apis: ["setInterval"]});
  globalThis.document = {visibilityState: "visible", addEventListener: () => {}, removeEventListener: () => {}};
  const page = {said, sent};
  const Page = () => {
    Object.assign(page, usePull(here, {tell: text => said.push(text), changed: () => {}}));
    return null;
  };
  render(h(Page), parent);
  t.after(() => {
    render(null, parent);
    delete globalThis.document;
  });
  const until = async (what, holds) => {
    for (let i = 0; i < 200 && !holds(); i++) await new Promise(done => setTimeout(done, 10));
    assert.ok(holds(), what);
  };
  await until("the page opens", () => page.pr);
  return {page, until, refresh: () => t.mock.timers.tick(30_000)};
}

test("a push while someone reads never slips into what they merge or approve", async t => {
  const site = start(t), {cookie} = await signIn(site), here = {repo: "kennel/lantern", number: 230}, [file] = PULLS.find(p => p.number === 230).diffs;
  const {page, until, refresh} = await openPull(t, site, cookie, here), read = page.pr.head;
  const remote = async () => (await (await site.visit("/api/pulls/kennel/lantern/230", {cookie})).json()).head;
  const comment = {head: read, path: file.filename, line: 12, side: "RIGHT", body: "Why this long?"}, dropped = [];
  site.github.push("kennel/lantern", 230, {...file, patch: file.patch + "\n+sneaky()"});
  refresh();
  await until("the page hears of the push", () => page.pr.newer);
  assert.notEqual(await remote(), read);
  assert.deepEqual([page.pr.head, page.pr.diffs[0].patch], [read, file.patch]);
  assert.equal(await page.act.merge(page.pr.head), false);
  assert.equal(await page.act.review("APPROVE", {body: "", comments: [], drop: () => {}}), false);
  assert.match(page.said.at(-1), /New commits arrived/);
  assert.equal((await (await site.visit("/api/queue", {cookie})).json()).sections.find(s => s.id === "merged").pulls.length, 2);

  page.act.catchUp();
  await until("the page shows the new commits", () => !page.pr.newer);
  assert.equal(page.pr.head, await remote());
  assert.match(page.pr.diffs[0].patch, /sneaky/);
  const late = {...comment, head: page.pr.head, line: 13, body: "And this?"};
  assert.equal(await page.act.review("APPROVE", {body: "Fine", comments: [comment, late], drop: (...gone) => dropped.push(...gone)}), true);
  assert.deepEqual(page.sent.slice(-2).map(({event, head, comments}) => [event, head, comments.map(c => c.body)]), [["COMMENT", read, ["Why this long?"]], ["APPROVE", page.pr.head, ["And this?"]]]);
  assert.deepEqual(dropped, [comment, late]);
  assert.equal(await page.act.merge(page.pr.head), true);
});

test("a file marked as viewed is unread again once it changes", async t => {
  const site = start(t), {cookie} = await signIn(site), [file] = PULLS.find(p => p.number === 230).diffs;
  const {page, until, refresh} = await openPull(t, site, cookie, {repo: "kennel/lantern", number: 230});
  await page.act.view(page.pr.diffs[0], true);
  await until("it is viewed", () => page.pr.diffs[0].viewed);
  site.github.push("kennel/lantern", 230, file);
  refresh();
  await until("the page hears of the push", () => page.pr.newer);
  page.act.catchUp();
  await until("it is unread", () => !page.pr.newer && !page.pr.diffs[0].viewed);
});

test("the queue shows what garmrr does with the newest commit", async t => {
  const site = start(t), {cookie} = await signIn(site), scope = "1:kennel/lantern:226";
  const state = async () => find(await all(site, cookie), 226).garmrr;
  const {head} = find(await all(site, cookie), 226);
  const push = (delivery, sha, event = "pull_request", more = {action: "synchronize", pull_request: {number: 226, head: {sha}}}) => {
    const body = JSON.stringify({installation: {id: 1}, repository: {full_name: "Kennel/Lantern"}, ...more});
    return worker.fetch(new Request(SITE + "/webhook", {method: "POST", body, headers: {"X-GitHub-Event": event, "X-GitHub-Delivery": delivery,
      "X-Hub-Signature-256": "sha256=" + createHmac("sha256", "github").update(body).digest("hex")}}), site.env);
  };
  assert.equal((await state()).state, "safe");
  assert.equal((await push("one", head)).status, 202);
  await push("one", head);
  assert.equal((await state()).state, "queued");
  const {generation} = await site.own(scope, {action: "claim", delivery: "one", owner: "o", kind: "review", sha: head});
  assert.equal((await state()).state, "reviewing");
  await site.own(scope, {action: "renew", delivery: "one", owner: "o", generation, sha: "c".repeat(40)});
  await site.own(scope, {action: "drop", delivery: "one"});
  assert.equal((await state()).state, "behind");
  t.mock.method(Date, "now", () => new Date().getTime() + 100_000);
  assert.equal((await state()).state, "safe");
  await site.own(scope, {action: "renew", delivery: "one", owner: "o", generation, sha: head});
  Date.now.mock.restore();
  await site.own(scope, {action: "finish", delivery: "one", owner: "o", generation});
  assert.deepEqual(await site.own(scope, {action: "status"}), {running: null, queued: [], failed: null});
  await push("one", head);
  assert.equal((await state()).state, "safe");

  await push("talk", null, "issue_comment", {action: "created", issue: {number: 226, pull_request: {}}, comment: {user: {type: "User"}, body: "thanks!"}});
  assert.equal((await state()).state, "safe");
  await push("ask", null, "issue_comment", {action: "created", issue: {number: 226, pull_request: {}}, comment: {user: {type: "User"}, body: "/garmrr full"}});
  assert.equal((await state()).state, "queued");
  globalThis.fetch.mock.mockImplementation(async () => new Response(null, {headers: {"X-Garmrr-Done": "ask"}}));
  await worker.queue({messages: [{body: {delivery: "ask", event: "issue_comment", payload: {action: "created", installation: {id: 1}, repository: {full_name: "kennel/lantern"}, issue: {number: 226}, comment: {body: "/garmrr full"}}}, ack() {}, retry() {}}]}, site.env);
  assert.deepEqual((await site.own(scope, {action: "status"})).queued, []);
});

test("a review that stopped or gave up is not shown as running, and an answer to a comment is no review", async t => {
  const {own} = start(t);
  const chat = await own("chat", {action: "claim", delivery: "c", owner: "o", kind: "chat"});
  assert.equal(chat.state, "claimed");
  assert.equal((await own("chat", {action: "status"})).running, null);
  await own("lost", {action: "claim", delivery: "l", owner: "o", kind: "review"});
  t.mock.method(Date, "now", () => new Date().getTime() + 100_000);
  assert.equal((await own("lost", {action: "status"})).running.alive, false);
  Date.now.mock.restore();
  const {generation} = await own("quota", {action: "claim", delivery: "q", owner: "o", kind: "review"});
  await own("quota", {action: "release", delivery: "q", owner: "o", generation, reason: "quota"});
  const {failed, running} = await own("quota", {action: "status"});
  assert.deepEqual([failed.reason, running], ["quota", null]);
});

test("a patch becomes rows that a comment can point at", () => {
  const found = rows("@@ -3,3 +3,3 @@ def f():\n same\n-old\n+new\n+more\n\\ No newline at end of file\n@@ -20 +21 @@\n-x\n+y");
  assert.deepEqual(found.map(r => [r.kind, r.side ?? null, r.line]), [["hunk", null, 3], ["same", "RIGHT", 3], ["removed", "LEFT", 4], ["added", "RIGHT", 4], ["added", "RIGHT", 5],
    ["hunk", null, 21], ["removed", "LEFT", 20], ["added", "RIGHT", 21]]);
});
