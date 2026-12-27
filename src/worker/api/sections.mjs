// Decides where a pull request belongs in the queue: with the person who has to move next. A pull request is in
// exactly one section and says why. Pure rules, no I/O.
export const SECTIONS = [
  ["review", "Needs your review"], ["returned", "Returned to you"], ["ready", "Ready to merge"], ["waiting", "Waiting for reviewers"],
  ["author", "Waiting for author"], ["drafts", "Drafts"], ["merged", "Recently merged"]];
const FAILED = new Set(["FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "STALE"]);
const PASSED = new Set(["SUCCESS", "NEUTRAL", "SKIPPED", "COMPLETED"]);
const STATES = {APPROVED: "approved", CHANGES_REQUESTED: "changes", COMMENTED: "commented"};

export const count = (n, noun) => `${n} ${noun}${n === 1 ? "" : "s"}`;
const names = people => people.length < 3 ? people.join(" and ") : `${people[0]} and ${people.length - 1} others`;
export const person = who => ({login: who?.login ?? "ghost", avatar: who?.avatarUrl ?? null, bot: who?.__typename === "Bot"});

export function checks(rollup) {
  if (!rollup) return null;
  const {checkRunCountsByState = [], statusContextCountsByState = []} = rollup.contexts;
  const sum = {passed: 0, failed: 0, running: 0};
  for (const {state, count: n} of [...checkRunCountsByState ?? [], ...statusContextCountsByState ?? []])
    sum[FAILED.has(state) ? "failed" : PASSED.has(state) ? "passed" : "running"] += n;
  return sum.passed + sum.failed + sum.running ? sum : null;
}

// Everyone who was asked or has reviewed, with their standing answer. A comment never replaces an approval.
export function reviewers(pr) {
  const people = new Map();
  const add = (who, state, sha) => people.set(who.login, {...person(who), state, current: sha === pr.headRefOid});
  for (const r of pr.latestReviews.nodes) if (r.author && STATES[r.state]) add(r.author, STATES[r.state], r.commit?.oid);
  for (const r of pr.opinions.nodes) if (r.author && STATES[r.state]) add(r.author, STATES[r.state], r.commit?.oid);
  people.delete(pr.author?.login);
  for (const {requestedReviewer: who} of pr.reviewRequests.nodes) {
    if (!who) continue;
    const login = who.login ?? who.name;
    people.set(login, {...person({...who, login}), team: who.__typename === "Team", state: "asked", current: true});
  }
  return [...people.values()];
}

// What garmrr is doing with the newest commit. The lease says what runs now, GitHub says what was found.
export function garmrr(head, seen, live) {
  const {running, queued = [], failed} = live ?? {};
  const now = running && (!running.sha || running.sha === head);
  if (now) return {state: running.alive ? "reviewing" : "stalled", since: running.since, sha: running.sha ?? null};
  if (queued.length) return {state: "queued", since: queued[0].since};
  if (running?.alive) return {state: "behind", since: running.since, sha: running.sha};
  if (seen?.sha === head) return {state: seen.verdict, headline: seen.headline};
  if (failed) return {state: "failed", since: failed.since, reason: failed.reason};
  return seen ? {state: "outdated", sha: seen.sha} : {state: "none"};
}

export function approval(pr) {
  const standing = state => pr.reviewers.filter(r => r.state === state).map(r => r.login);
  const changes = standing("changes"), approved = standing("approved");
  if (pr.decision === "CHANGES_REQUESTED" || changes.length) return {state: "changes", by: changes};
  if (pr.decision === "APPROVED" || (!pr.decision && approved.length)) return {state: "approved", by: approved};
  return {state: pr.decision === "REVIEW_REQUIRED" ? "required" : "none", by: standing("asked")};
}

function mine(pr) {
  const {high, medium, other} = pr.findings, open = high + medium + other;
  const reasons = [
    pr.approval.state === "changes" && (pr.approval.by.length ? `${names(pr.approval.by)} asked for changes` : "Changes requested"),
    open && `${count(open, "open finding")} from garmrr`,
    pr.conversations && `${count(pr.conversations, "conversation")} to answer`,
    pr.checks?.failed && `${count(pr.checks.failed, "check")} failed`,
    pr.conflict && `Conflicts with ${pr.base}`].filter(Boolean);
  if (reasons.length) return ["returned", reasons.join(", ")];
  if (pr.approval.state === "approved") return ["ready", pr.approval.by.length ? `Approved by ${names(pr.approval.by)}` : "Approved"];
  if (pr.approval.state === "none" && !pr.approval.by.length && pr.garmrr.state === "safe") return ["ready", "garmrr found nothing, and no review is required"];
  return ["waiting", pr.approval.by.length ? `Waiting for ${names(pr.approval.by)}` : "No reviewer yet"];
}

function theirs(pr) {
  const {you, approval: {state, by}} = pr;
  const people = pr.reviewers.filter(r => !r.bot);
  if (you.asked) return ["review", you.state ? "Asked for your review again" : "Asked for your review"];
  if (you.state && you.state !== "approved" && !you.current) return ["review", "New commits since your review"];
  if (!people.length) return ["review", "No reviewer yet"];
  if (state === "changes") return ["author", by.length ? `${names(by)} asked for changes` : "Changes requested"];
  if (state === "approved") return ["ready", by.length ? `Approved by ${names(by)}` : "Approved"];
  if (you.state === "commented") return pr.conversations ? ["author", "You commented"] : ["review", "You commented and have not decided"];
  return ["waiting", by.length ? `Waiting for ${names(by)}` : "Needs another approval"];
}

export function place(pr) {
  if (pr.state === "MERGED") return ["merged", null];
  if (pr.draft) return ["drafts", null];
  return pr.mine ? mine(pr) : theirs(pr);
}

export function arrange(pulls) {
  const newest = (a, b) => b.updated.localeCompare(a.updated);
  return SECTIONS.map(([id, title]) => {
    const found = pulls.filter(p => p.section === id).sort(newest);
    return {id, title, pulls: id === "review" ? found.reverse() : found};
  });
}

export function row(pr, repo, {finding, overview, live, conversation}) {
  const all = (pr.reviewThreads?.nodes ?? []).filter(t => !t.isResolved);
  const findings = {high: 0, medium: 0, other: 0};
  let conversations = 0;
  for (const thread of all) {
    const found = finding(thread);
    if (found) findings[found.severity ?? "other"]++;
    else if (conversation(thread) !== pr.author?.login) conversations++;
  }
  const people = reviewers(pr), latest = pr.viewerLatestReview;
  const base = {
    repo, number: pr.number, title: pr.title, url: pr.url, state: pr.state, draft: pr.isDraft, mine: pr.viewerDidAuthor,
    author: person(pr.author), created: pr.createdAt, updated: pr.mergedAt ?? pr.updatedAt,
    additions: pr.additions, deletions: pr.deletions, files: pr.changedFiles, head: pr.headRefOid, branch: pr.headRefName, base: pr.baseRefName,
    decision: pr.reviewDecision, conflict: pr.mergeable === "CONFLICTING", reviewers: people, findings, conversations,
    checks: checks(pr.statusCheckRollup), garmrr: garmrr(pr.headRefOid, overview, live)};
  const standing = people.find(r => r.login === pr.viewer && r.state !== "asked");
  base.you = {asked: Boolean(pr.viewerLatestReviewRequest) || people.some(r => r.login === pr.viewer && r.state === "asked"),
    state: standing?.state ?? STATES[latest?.state] ?? null, current: standing?.current ?? latest?.commit?.oid === pr.headRefOid};
  base.approval = approval(base);
  [base.section, base.why] = place(base);
  return base;
}

// What stands between this pull request and the merge, the way a person would check it.
export function gates(pr, checksHidden) {
  const {high, medium, other} = pr.findings, open = high + medium + other, {state, by} = pr.approval;
  const said = {reviewing: "Reviewing now", stalled: "Stopped in the middle, and will start again", queued: "Waiting for its turn", behind: "Reviewing an older commit",
    failed: pr.garmrr.reason === "quota" ? "Gave up: the model account is out of quota" : "Gave up after three tries",
    outdated: "Has not seen the newest commit", none: "Has not reviewed this yet"}[pr.garmrr.state];
  return [
    {id: "garmrr", name: "garmrr", ok: open ? false : pr.garmrr.state === "safe" ? true : null,
      detail: [said, open ? count(open, "open finding") : said ? null : ["block", "call"].includes(pr.garmrr.state) ? "Every finding is closed" : pr.garmrr.headline].filter(Boolean).join(", ")},
    {id: "review", name: "Review", ok: state === "approved" ? true : state === "none" ? null : false, detail: {
      approved: by.length ? `Approved by ${names(by)}` : "Approved", changes: by.length ? `${names(by)} asked for changes` : "Changes requested",
      required: by.length ? `Approval required, asked ${names(by)}` : "Approval required, nobody asked yet",
      none: by.length ? `Asked ${names(by)}` : "No approval required"}[state]},
    {id: "checks", name: "Checks", ok: !pr.checks ? null : pr.checks.failed ? false : pr.checks.running ? null : true,
      detail: checksHidden ? "garmrr may not read checks yet" : !pr.checks ? "None on this commit" : [
        pr.checks.failed && `${pr.checks.failed} failed`, pr.checks.running && `${pr.checks.running} running`, pr.checks.passed && `${pr.checks.passed} passed`].filter(Boolean).join(", ")},
    {id: "conversations", name: "Conversations", ok: !pr.conversations, detail: pr.conversations ? `${count(pr.conversations, "conversation")} waiting for the author` : "All answered"},
    {id: "conflicts", name: "Conflicts", ok: !pr.conflict, detail: pr.conflict ? `Conflicts with ${pr.base}` : `None with ${pr.base}`}];
}
