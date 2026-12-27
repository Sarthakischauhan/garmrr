// Plays the parts of GitHub that the review queue uses, on pull requests kept in memory. Tests and the preview share it.
const now = () => new Date().toISOString();
const json = (data, status = 200) => Response.json(data, {status});
const html = text => "<p>" + text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replace(/`([^`]+)`/g, "<code>$1</code>").replaceAll("\n\n", "</p><p>") + "</p>";
const person = (login, type = "User") => ({login, avatarUrl: "", __typename: type});
let last = 9000;
const said = (author, body, extra) => ({id: "C_" + ++last, databaseId: last, author, body, bodyHTML: html(body), createdAt: now(), url: "https://github.com/#comment-" + last, ...extra});

export function play(pulls, viewer = "robin") {
  const me = person(viewer), calls = [];
  const repos = [...new Set(pulls.map(p => p.repo))];
  const find = (repo, number) => pulls.find(p => p.repo === repo && p.number === Number(number));
  const thread = id => pulls.flatMap(p => p.reviewThreads.nodes).find(t => t.id === id);
  const view = t => ({...t, first: {nodes: t.comments.nodes.slice(0, 1)}, last: {nodes: t.comments.nodes.slice(-1)}});
  const shown = p => ({...p, viewerDidAuthor: p.author.login === viewer, reviewThreads: {nodes: p.reviewThreads.nodes.map(view)},
    viewerLatestReview: p.latestReviews.nodes.findLast(r => r.author.login === viewer) ?? null,
    viewerLatestReviewRequest: p.reviewRequests.nodes.some(r => r.requestedReviewer.login === viewer) ? {id: "RR"} : null});

  const data = {
    Queue: ({ids}) => ({viewer: me, nodes: ids.map(id => {
      const own = pulls.filter(p => p.repo === id).map(shown), open = own.filter(p => p.state === "OPEN");
      return {__typename: "Repository", nameWithOwner: id, open: {totalCount: open.length, nodes: open}, merged: {nodes: own.filter(p => p.state === "MERGED")}};
    })}),
    Pull: ({owner, name, number}) => {
      const pr = find(`${owner}/${name}`, number);
      return {viewer: me, repository: pr ? {nameWithOwner: pr.repo, viewerPermission: "WRITE", viewerDefaultMergeMethod: "SQUASH", pullRequest: shown(pr)} : null};
    },
    Resolve: ({id}) => void Object.assign(thread(id), {isResolved: true, viewerCanResolve: false, viewerCanUnresolve: true}),
    Unresolve: ({id}) => void Object.assign(thread(id), {isResolved: false, viewerCanResolve: true, viewerCanUnresolve: false}),
    Viewed: ({id, path}) => { pulls.find(p => p.id === id).files.nodes.find(f => f.path === path).viewerViewedState = "VIEWED"; },
    Unviewed: ({id, path}) => { pulls.find(p => p.id === id).files.nodes.find(f => f.path === path).viewerViewedState = "UNVIEWED"; }};

  function review(pr, {event, body = "", comments = [], commit_id: oid}) {
    if (pr.author.login === viewer && event !== "COMMENT") return json({message: "Unprocessable Entity", errors: [`Can not ${event === "APPROVE" ? "approve" : "request changes on"} your own pull request`]}, 422);
    const state = {APPROVE: "APPROVED", REQUEST_CHANGES: "CHANGES_REQUESTED", COMMENT: "COMMENTED"}[event];
    const made = {...said(me, body), state, submittedAt: now(), commit: {oid}, bodyHTML: body && html(body)};
    pr.reviews.nodes.push(made);
    for (const list of state === "COMMENTED" ? ["latestReviews"] : ["latestReviews", "opinions"])
      pr[list].nodes = [...pr[list].nodes.filter(r => r.author.login !== viewer), made];
    pr.reviewRequests.nodes = pr.reviewRequests.nodes.filter(r => r.requestedReviewer.login !== viewer);
    if (pr.reviewDecision && state !== "COMMENTED") pr.reviewDecision = state;
    if (state === "APPROVED" && pr.mergeStateStatus === "BLOCKED") pr.mergeStateStatus = "CLEAN";
    for (const c of comments) pr.reviewThreads.nodes.push({id: "T_" + ++last, isResolved: false, isOutdated: false, path: c.path, line: c.line, startLine: c.start_line ?? null, originalLine: c.line, diffSide: c.side,
      subjectType: "LINE", viewerCanResolve: true, viewerCanUnresolve: false, viewerCanReply: true, comments: {nodes: [said(me, c.body)]}});
    return json({id: last});
  }

  async function answer(request) {
    const url = new URL(request.url), path = url.pathname.replace(/^\/github/, "");
    if (path === "/login/oauth/authorize") {
      const back = new URL(url.searchParams.get("redirect_uri"));
      back.search = new URLSearchParams({code: "sample", state: url.searchParams.get("state")});
      return Response.redirect(back.href, 302);
    }
    const body = request.method === "GET" ? null : await request.json();
    if (path === "/login/oauth/access_token") return json(body.code === "sample" ? {access_token: "ghu_sample", expires_in: 28800} : {error: "bad_verification_code"});
    if (request.headers.get("Authorization") !== "Bearer ghu_sample") return json({message: "Bad credentials"}, 401);
    calls.push({method: request.method, path, body});
    if (path === "/graphql") {
      const operation = /^(?:query|mutation) (\w+)/.exec(body.query)[1];
      return json({data: data[operation](body.variables) ?? {[operation]: {}}});
    }
    if (path === "/user/installations") return json({installations: [{id: 1}]});
    if (path === "/user/installations/1/repositories") return json({repositories: repos.map(r => ({node_id: r, full_name: r, pushed_at: "2026-01-01T00:00:00Z"}))});
    const [, repo, kind, number, action, comment] = /^\/repos\/([^/]+\/[^/]+)\/(pulls|issues)\/(\d+)(?:\/(\w+))?(?:\/(\d+)\/replies)?$/.exec(path) ?? [];
    const pr = repo && find(repo, number);
    if (!pr) return json({message: "Not Found"}, 404);
    if (request.method === "GET") return json(action === "files" ? (url.searchParams.get("page") === "1" ? pr.diffs : []) : {head: {sha: pr.headRefOid}});
    if (action === "reviews") return review(pr, body);
    if (action === "merge") {
      if (body.sha !== pr.headRefOid) return json({message: "Head branch was modified. Review and try the merge again."}, 409);
      Object.assign(pr, {state: "MERGED", mergedAt: now()});
    } else if (comment) pr.reviewThreads.nodes.find(t => t.comments.nodes[0].databaseId === Number(comment)).comments.nodes.push(said(me, body.body));
    else if (kind === "issues") pr.comments.nodes.push(said(me, body.body));
    return json({merged: true});
  }
  function push(repo, number, change) {
    const pr = find(repo, number), before = pr.headRefOid;
    pr.headRefOid = before.slice(1) + before[0];
    pr.updatedAt = now();
    pr.diffs = pr.diffs.map(f => f.filename === change.filename ? change : f);
    pr.files.nodes.find(f => f.path === change.filename).viewerViewedState = "DISMISSED";
  }
  return Object.assign(answer, {calls, push});
}
