import assert from "node:assert/strict";
import {readFileSync, readdirSync} from "node:fs";
import {dirname, join, relative} from "node:path";
import test from "node:test";
import {fileURLToPath} from "node:url";

const WORKER = fileURLToPath(new URL("../../src/worker/", import.meta.url));
const text = f => readFileSync(join(WORKER, f), "utf8");
const imports = f => [...text(f).matchAll(/from "(\.[^"]+)"/g)].map(([, to]) => relative(WORKER, join(WORKER, dirname(f), to)));
const held = folder => readdirSync(join(WORKER, folder)).map(f => `${folder}/${f}`);

test("delivery stands alone, and the API only asks it what garmrr is doing", () => {
  for (const file of [...held("delivery"), ...held("api")])
    for (const used of imports(file))
      assert.ok(dirname(used) === dirname(file) || (file.startsWith("api/") && used === "delivery/owner.mjs"), `${file} uses ${used}`);
});

test("every module of the Worker is in use, named in the README and copied into the image", () => {
  const seen = new Set(), visit = file => {
    if (seen.has(file)) return;
    seen.add(file);
    imports(file).forEach(visit);
  };
  visit("worker.mjs");
  assert.deepEqual([...seen].sort(), ["worker.mjs", "chips.mjs", ...held("delivery"), ...held("api")].sort());
  for (const file of seen) assert.ok(text("README.md").includes(`\`${file.split("/").at(-1)}\``), file);
  for (const folder of ["worker/delivery", "worker/api", "web/app"]) {
    assert.match(text("Dockerfile"), new RegExp(`^COPY ${folder} `, "m"));
    assert.match(text("Dockerfile.dockerignore"), new RegExp(`^!${folder}$`, "m"));
  }
});
