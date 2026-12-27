// One pull request in the review queue: its changes, conversations and checks, with what garmrr said about it.
import {live} from "../delivery/owner.mjs";
import {botName, readers} from "./findings.mjs";
import {gates, person, row} from "./sections.mjs";

const MERGES = {CLEAN: null, UNSTABLE: null, HAS_HOOKS: null, UNKNOWN: "GitHub is still checking whether this can merge",
  BEHIND: "The branch is behind and has to be updated first", BLOCKED: "Branch protection blocks this merge", DIRTY: "Conflicts have to be solved first"};

export async function pull(github, env, repo, number) {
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
