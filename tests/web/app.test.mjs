import assert from "node:assert/strict";
import {readFileSync, readdirSync} from "node:fs";
import {dirname, join, relative} from "node:path";
import test from "node:test";
import {fileURLToPath} from "node:url";
import {narrow} from "../../src/web/app/data/queue.mjs";
import {path, read} from "../../src/web/app/data/route.mjs";
import {colored} from "../../src/web/app/files/colors.mjs";

const APP = fileURLToPath(new URL("../../src/web/app/", import.meta.url));
const MAY_USE = {data: [], ui: [], facts: ["ui"], shell: ["ui", "data"], inbox: ["ui", "data", "facts"], files: ["ui", "data", "facts"], pull: ["ui", "data", "facts", "files"]};
const files = readdirSync(APP, {recursive: true}).filter(f => !f.startsWith("vendor"));
const text = f => readFileSync(join(APP, f), "utf8");
const imports = f => [...text(f).matchAll(/from "(\.[^"]+)"/g)].map(([, to]) => relative(APP, join(APP, dirname(f), to)));

test("each folder of the app uses only the ones below it", () => {
  for (const file of files.filter(f => f.endsWith(".mjs") && f !== "app.mjs"))
    for (const used of imports(file)) {
      const [from, to] = [dirname(file), dirname(used)];
      assert.ok(to === "vendor" || to === from || MAY_USE[from].includes(to), `${file} uses ${used}`);
    }
});

test("every module and stylesheet is there and in use", () => {
  const seen = new Set(), visit = file => {
    if (seen.has(file) || file.startsWith("vendor")) return;
    seen.add(file);
    imports(file).forEach(visit);
  };
  visit("app.mjs");
  assert.deepEqual([...seen].sort(), files.filter(f => f.endsWith(".mjs")).sort());
  const linked = [...text("index.html").matchAll(/href="\/(styles\/[^"]+)"/g)].map(([, sheet]) => sheet);
  assert.deepEqual(linked.sort(), files.filter(f => f.endsWith(".css")).sort());
});

test("only the tokens name a color", () => {
  for (const file of files.filter(f => /^styles\/(?!tokens)/.test(f))) assert.doesNotMatch(text(file), /#[0-9a-f]{3,8}\b|rgba?\(/i, file);
});

test("an address leads to a pull request and back", () => {
  assert.deepEqual(read("/kennel/harbor/pull/412/files"), {repo: "kennel/harbor", number: 412, tab: "files"});
  assert.equal(read("/"), null);
  assert.equal(path(read("/kennel/harbor/pull/412")), "/kennel/harbor/pull/412");
  assert.equal(path({repo: "kennel/harbor", number: 412}, "files"), "/kennel/harbor/pull/412/files");
});

test("search narrows every section by title, author, branch, number and repository", () => {
  const pr = (number, title, repo) => ({number, title, repo, author: {login: "robin"}, branch: "fix-dates"});
  const sections = [{id: "review", pulls: [pr(1, "Cap refunds", "kennel/harbor"), pr(2, "Load the map", "kennel/lantern")]}, {id: "drafts", pulls: []}];
  const found = (search, repo) => narrow(sections, search, repo).map(s => s.pulls.map(p => p.number));
  assert.deepEqual(found(" REFUNDS ", ""), [[1], []]);
  assert.deepEqual(found("#2", ""), [[2], []]);
  assert.deepEqual(found("fix-dates", "kennel/lantern"), [[2], []]);
  assert.deepEqual(found("", ""), [[1, 2], []]);
});

test("coloring never changes the code", () => {
  for (const [line, name] of [["  return f\"{a}\"  # note", "a.py"], ["const x = 'it' // 12", "a.ts"], ["plain # text", "a.md"]])
    assert.equal(colored(line, name).map(([, part]) => part).join(""), line);
});
