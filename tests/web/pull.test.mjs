import assert from "node:assert/strict";
import test from "node:test";
import {PULLS} from "../../src/worker/sample/pulls.mjs";
import {signIn, start} from "../../src/worker/sample/site.mjs";
import {usePull} from "../../src/web/app/data/pull.mjs";
import {rows} from "../../src/web/app/files/patch.mjs";
import {h, render} from "../../src/web/app/vendor/preact.mjs";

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

test("a patch becomes rows that a comment can point at", () => {
  const found = rows("@@ -3,3 +3,3 @@ def f():\n same\n-old\n+new\n+more\n\\ No newline at end of file\n@@ -20 +21 @@\n-x\n+y");
  assert.deepEqual(found.map(r => [r.kind, r.side ?? null, r.line]), [["hunk", null, 3], ["same", "RIGHT", 3], ["removed", "LEFT", 4], ["added", "RIGHT", 4], ["added", "RIGHT", 5],
    ["hunk", null, 21], ["removed", "LEFT", 20], ["added", "RIGHT", 21]]);
});
