// Invented pull requests for the preview and the tests, one for each place in the queue.
const ago = minutes => new Date(Date.now() - minutes * 60000).toISOString();
const person = (login, type = "User") => ({login, avatarUrl: login === "garmrr" ? "/favicon.svg" : "", __typename: type});
const CHIPS = "https://raw.githubusercontent.com/Sarthakischauhan/garmrr/main/assets/chips/";
const code = text => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
const html = text => text.split("\n\n").map(part => part.startsWith("<img") ? `<p>${part}</p>` : `<p>${code(part)}</p>`).join("");
let last = 100;

function comment(login, body, minutes, type) {
  const id = ++last;
  return {id: "C_" + id, databaseId: id, author: person(login, type), body, bodyHTML: html(body), createdAt: ago(minutes), url: "https://github.com/#comment-" + id};
}

const finding = (severity, title, text, proof) => [`**${title}**`,
  [`<img src="${CHIPS}${severity}.svg" alt="${severity === "high" ? "High" : "Medium"}" height="20">`, proof && `<img src="${CHIPS}reproduced.svg" alt="Reproduced" height="20">`, "<kbd>gpt-5.4-mini</kbd>"].filter(Boolean).join(" "), text].join("\n\n");
const thread = (path, line, comments, more) => ({id: "T_" + ++last, isResolved: false, isOutdated: false, path, line, startLine: null, originalLine: line, diffSide: "RIGHT", subjectType: "LINE",
  viewerCanResolve: true, viewerCanUnresolve: false, viewerCanReply: true, comments: {nodes: comments}, ...more});
const review = (login, state, oid, minutes, body = "") => ({id: "R_" + ++last, author: person(login, login === "garmrr" ? "Bot" : "User"), state, commit: {oid}, submittedAt: ago(minutes), bodyHTML: body && html(body), url: "https://github.com/#review-" + last});
const overview = (sha, headline, about, minutes) => comment("garmrr", `<!-- garmrr:${sha}:0 --><!-- garmrr-complete -->\n## 🐾 ${headline}\n\n<!-- garmrr-about -->\n${about}\n<!-- /garmrr-about -->`, minutes, "Bot");
const sha = seed => (seed.toString(16) + "c41e7").repeat(8).slice(0, 40);

function pull(repo, number, title, author, minutes, {files = [], passed = 6, failed = 0, running = 0, asked = [], reviews = [], threads = [], comments = [], body = "", ...more} = {}) {
  const head = sha(number), sum = side => files.reduce((n, f) => n + f[side], 0);
  const runs = [["SUCCESS", passed], ["FAILURE", failed], ["IN_PROGRESS", running]].filter(([, n]) => n);
  const names = ["build", "lint", "types", "unit", "integration", "migrations", "smoke", "docs"];
  return {repo, id: "PR_" + number, number, title, url: `https://github.com/${repo}/pull/${number}`, author: person(author), state: "OPEN", isDraft: false, createdAt: ago(minutes + 300), updatedAt: ago(minutes), mergedAt: null,
    additions: sum("additions"), deletions: sum("deletions"), changedFiles: files.length, headRefOid: head, headRefName: title.toLowerCase().replace(/[^a-z]+/g, "-").slice(0, 32), baseRefName: "main",
    reviewDecision: null, mergeable: "MERGEABLE", mergeStateStatus: failed ? "UNSTABLE" : "CLEAN", bodyHTML: html(body), diffs: files,
    files: {nodes: files.map(f => ({path: f.filename, viewerViewedState: "UNVIEWED"}))},
    reviewRequests: {nodes: asked.map(login => ({requestedReviewer: person(login)}))},
    reviews: {nodes: reviews}, latestReviews: {nodes: reviews}, opinions: {nodes: reviews.filter(r => r.state !== "COMMENTED")},
    reviewThreads: {nodes: threads}, comments: {nodes: comments},
    statusCheckRollup: {contexts: {checkRunCountsByState: runs.map(([state, count]) => ({state, count})), statusContextCountsByState: []}},
    checks: {contexts: {nodes: runs.flatMap(([state, n]) => Array(n).fill(state)).map((state, i) => ({__typename: "CheckRun", name: names[i], conclusion: state === "IN_PROGRESS" ? null : state, status: state === "IN_PROGRESS" ? state : "COMPLETED", detailsUrl: "https://github.com/"}))}},
    ...more};
}

function file(filename, patch, status = "modified") {
  const rows = patch.split("\n");
  return {filename, status, patch, additions: rows.filter(r => r.startsWith("+")).length, deletions: rows.filter(r => r.startsWith("-")).length};
}

const REFUNDS = file("payments/refunds.py", `@@ -18,16 +18,29 @@ class Refunds:
     def __init__(self, ledger, gateway):
         self.ledger = ledger
         self.gateway = gateway
 
-    def refund(self, charge, amount):
-        self.gateway.refund(charge.id, amount)
-        self.ledger.record(charge.id, -amount)
+    def refund(self, charge, amount, key=None):
+        """Refund part of a charge. The same key never refunds twice."""
+        if amount <= 0:
+            raise ValueError("A refund needs a positive amount")
+        key = key or f"refund:{charge.id}"
+        if self.ledger.seen(key):
+            return self.ledger.find(key)
+        if self.refunded(charge) + amount > charge.amount:
+            raise TooMuch(charge.id)
+        receipt = self.gateway.refund(charge.id, amount, key=key)
+        self.ledger.record(key, -amount)
+        return receipt
 
     def refunded(self, charge):
-        return sum(e.amount for e in self.ledger.entries(charge.id))
+        # Refunds are stored as negative entries.
+        return -sum(e.amount for e in self.ledger.entries(charge.id) if e.amount < 0)
 
 
 class TooMuch(Exception):
     pass`);
const LEDGER = file("payments/ledger.py", `@@ -7,9 +7,15 @@ class Ledger:
     def entries(self, charge):
         return [e for e in self.rows if e.charge == charge]
 
-    def record(self, charge, amount):
-        self.rows.append(Entry(charge, amount))
+    def seen(self, key):
+        return key in self.keys
+
+    def find(self, key):
+        return self.keys[key]
+
+    def record(self, key, amount):
+        self.keys[key] = Entry(key, amount)
 
     def total(self):
         return sum(e.amount for e in self.rows)`);
const REFUND_TESTS = file("tests/test_refunds.py", `@@ -0,0 +1,14 @@
+from payments.refunds import Refunds, TooMuch
+
+
+def test_a_repeated_request_refunds_once(shop):
+    first = shop.refunds.refund(shop.charge, 500, key="r-1")
+    again = shop.refunds.refund(shop.charge, 500, key="r-1")
+    assert first == again
+    assert shop.gateway.calls == 1
+
+
+def test_more_than_the_charge_is_refused(shop):
+    with raises(TooMuch):
+        shop.refunds.refund(shop.charge, shop.charge.amount + 1)`, "added");
const RETRY = file("web/lib/retry.ts", `@@ -1,9 +1,14 @@
 export async function retry<T>(run: () => Promise<T>, times = 3): Promise<T> {
-  for (let i = 0; i < times; i++) {
-    try { return await run(); } catch {}
+  let last: unknown;
+  for (let turn = 0; turn < times; turn++) {
+    try {
+      return await run();
+    } catch (error) {
+      last = error;
+      await wait(2 ** turn * 200);
+    }
   }
-  throw new Error("gave up");
+  throw last;
 }`);
const small = (name, plus, minus) => file(name, `@@ -1,${minus} +1,${plus} @@\n` + [...Array(minus)].map((_, i) => `-old line ${i + 1}`).concat([...Array(plus)].map((_, i) => `+new line ${i + 1}`)).join("\n"));

const HARBOR = "kennel/harbor", LANTERN = "kennel/lantern";
export const PULLS = [
  pull(HARBOR, 412, "Make refunds idempotent and cap them at the charge", "maya-lindqvist", 95, {files: [REFUNDS, LEDGER, REFUND_TESTS], asked: ["robin"], reviewDecision: "REVIEW_REQUIRED", mergeStateStatus: "BLOCKED",
    body: "Support refunded one order twice last week because the browser sent the request again.\n\nA refund now takes a key and runs once for each key. It also refuses more than what is left of the charge.",
    comments: [overview(sha(412), "2 open bugs to fix before merging", "A refund now carries a key, so a repeated request returns the first receipt. Refunds above the charge are refused.\n\nTwo refunds of one charge without a key share `refund:<charge>`, so the second one never reaches the gateway.", 80), comment("maya-lindqvist", "Robin, can you look at the key? I am not sure the default is right.", 90)],
    threads: [
      thread("payments/refunds.py", 26, [comment("garmrr", finding("high", "A second partial refund is silently skipped", "Without a key, every refund of a charge uses `refund:{charge.id}`. After a first partial refund, a second one finds that key, returns the old receipt and refunds nothing. The caller sees a success.\n\nBuild the default from the amount and the refunds so far, or make the key required.", true), 82, "Bot")]),
      thread("payments/ledger.py", 17, [comment("garmrr", finding("medium", "Refunds no longer count towards the total", "`record` now writes to `self.keys` and `total` still sums `self.rows`, so a refund stops lowering the balance.\n\nAppend the entry to `self.rows` as well."), 82, "Bot")]),
      thread("payments/refunds.py", 24, [comment("devon-abara", "Should zero be allowed for a goodwill note?", 70), comment("maya-lindqvist", "No, those go through `notes`.", 60)], {isResolved: true, viewerCanResolve: false, viewerCanUnresolve: true})]}),
  pull(LANTERN, 230, "Wait longer between retries and keep the last error", "devon-abara", 34, {files: [RETRY], asked: ["robin"], running: 2, passed: 4, body: "The old loop retried at once and hid why it failed."}),
  pull(HARBOR, 398, "Move webhooks to the new signing keys", "tomasz-wrona", 1500, {files: [small("webhooks/verify.py", 48, 22), small("webhooks/keys.py", 31, 0)], reviews: [review("robin", "CHANGES_REQUESTED", sha(7), 2900, "The old keys have to keep working for a day.")],
    comments: [overview(sha(398), "All clear, safe to merge", "Both the old and the new key are accepted until the switch date.", 1480)]}),
  pull(HARBOR, 409, "Show the settlement date on invoices", "robin", 160, {files: [small("invoices/render.py", 37, 9), small("invoices/totals.py", 12, 4)], failed: 1, passed: 5, asked: ["maya-lindqvist"],
    comments: [overview(sha(409), "1 open bug, your call", "Invoices now show when the money arrives.", 150)],
    threads: [thread("invoices/render.py", 14, [comment("garmrr", finding("medium", "The date is a day early west of Greenwich", "The settlement date is read in UTC and printed as a local date."), 150, "Bot")])]}),
  pull(LANTERN, 226, "Load the map only when it is on screen", "robin", 300, {files: [small("web/map/Map.tsx", 26, 41)], reviews: [review("maya-lindqvist", "APPROVED", sha(226), 200, "Lovely, first paint feels instant."), review("garmrr", "APPROVED", sha(226), 280)],
    comments: [overview(sha(226), "All clear, safe to merge", "The map loads when it scrolls into view and keeps its height before that.", 280)]}),
  pull(HARBOR, 415, "Split the nightly export into batches", "robin", 6, {files: [small("exports/nightly.py", 88, 53), small("exports/batch.py", 64, 0), small("tests/test_exports.py", 71, 12)], asked: ["devon-abara", "maya-lindqvist"], running: 5, passed: 1}),
  pull(LANTERN, 221, "Replace the date picker", "ines-carvalho", 2600, {files: [small("web/forms/DatePicker.tsx", 140, 212)], reviews: [review("devon-abara", "CHANGES_REQUESTED", sha(221), 2400, "Arrow keys do not move the day.")], comments: [overview(sha(221), "All clear, safe to merge", "", 2500)]}),
  pull(HARBOR, 401, "Try a queue in front of the gateway", "robin", 4300, {files: [small("gateway/queue.py", 120, 0)], isDraft: true}),
  pull(LANTERN, 219, "Cache tiles for offline use", "maya-lindqvist", 1300, {files: [small("web/map/tiles.ts", 52, 8)], state: "MERGED", mergedAt: ago(1300), reviews: [review("robin", "APPROVED", sha(219), 1400)]}),
  pull(HARBOR, 396, "Stop logging full card tokens", "robin", 3000, {files: [small("payments/log.py", 9, 9)], state: "MERGED", mergedAt: ago(3000), reviews: [review("tomasz-wrona", "APPROVED", sha(396), 3100)]})];

export const LIVE = [
  {scope: "1:kennel/lantern:230", action: "queue", delivery: "a", sha: sha(230)},
  {scope: "1:kennel/lantern:230", action: "claim", delivery: "a", owner: "o", kind: "review", sha: sha(230)},
  {scope: "1:kennel/harbor:415", action: "queue", delivery: "b", sha: sha(415)}];
