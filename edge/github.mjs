// GitHub as the signed-in person sees it. Every read and write of the review queue goes through here with their token.
const PERSON = "login avatarUrl __typename";
const ROW = `
  number title url isDraft state createdAt updatedAt mergedAt additions deletions changedFiles
  headRefOid headRefName baseRefName viewerDidAuthor reviewDecision mergeable
  author { ${PERSON} }
  reviewRequests(first: 20) { nodes { requestedReviewer { __typename
    ... on User { login avatarUrl } ... on Bot { login avatarUrl } ... on Mannequin { login avatarUrl } ... on Team { name slug } } } }
  latestReviews(first: 30) { nodes { state submittedAt commit { oid } author { ${PERSON} } } }
  opinions: latestOpinionatedReviews(first: 30) { nodes { state submittedAt commit { oid } author { ${PERSON} } } }
  viewerLatestReview { state commit { oid } }
  viewerLatestReviewRequest { id }
  statusCheckRollup { contexts(first: 1) {
    checkRunCountsByState { state count } statusContextCountsByState { state count } } }`;
const QUEUE = `query Queue($ids: [ID!]!) {
  viewer { ${PERSON} }
  nodes(ids: $ids) { ... on Repository { nameWithOwner
    open: pullRequests(states: OPEN, first: 40, orderBy: {field: UPDATED_AT, direction: DESC}) { totalCount nodes { ${ROW}
      comments(first: 20) { nodes { author { login } body url } }
      reviewThreads(first: 60) { nodes { isResolved
        first: comments(first: 1) { nodes { author { login } body } }
        last: comments(last: 1) { nodes { author { login } } } } }
    } }
    merged: pullRequests(states: MERGED, first: 10, orderBy: {field: UPDATED_AT, direction: DESC}) { nodes { ${ROW} } }
  } }
}`;
const PULL = `query Pull($owner: String!, $name: String!, $number: Int!) {
  viewer { ${PERSON} }
  repository(owner: $owner, name: $name) {
    nameWithOwner viewerPermission viewerDefaultMergeMethod
    pullRequest(number: $number) { ${ROW}
      id bodyHTML mergeStateStatus
      comments(first: 100) { nodes { id author { ${PERSON} } body bodyHTML createdAt url } }
      reviews(first: 100) { nodes { id author { ${PERSON} } state bodyHTML submittedAt url } }
      reviewThreads(first: 100) { nodes { id isResolved isOutdated path line startLine diffSide originalLine subjectType
        viewerCanResolve viewerCanUnresolve viewerCanReply
        comments(first: 50) { nodes { databaseId author { ${PERSON} } body bodyHTML createdAt url } } } }
      files(first: 100) { nodes { path viewerViewedState } }
      checks: statusCheckRollup { contexts(first: 100) { nodes { __typename
        ... on CheckRun { name conclusion status detailsUrl }
        ... on StatusContext { context state targetUrl } } } }
    }
  }
}`;
const RESOLVE = `mutation Resolve($id: ID!) { resolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }`;
const UNRESOLVE = `mutation Unresolve($id: ID!) { unresolveReviewThread(input: {threadId: $id}) { thread { isResolved } } }`;
const VIEWED = `mutation Viewed($id: ID!, $path: String!) { markFileAsViewed(input: {pullRequestId: $id, path: $path}) { clientMutationId } }`;
const UNVIEWED = `mutation Unviewed($id: ID!, $path: String!) { unmarkFileAsViewed(input: {pullRequestId: $id, path: $path}) { clientMutationId } }`;
export const QUERIES = {QUEUE, PULL, RESOLVE, UNRESOLVE, VIEWED, UNVIEWED};
const MOST_REPOSITORIES = 30, MOST_FILES = 300;

export class GitHubError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export class GitHub {
  constructor(env, token) {
    this.root = env.GITHUB_API_URL || "https://api.github.com";
    this.token = token;
  }

  async send(method, path, body) {
    const res = await fetch(this.root + path, {
      method, redirect: "manual", signal: AbortSignal.timeout(25_000), ...(body && {body: JSON.stringify(body)}),
      headers: {Accept: "application/vnd.github+json", Authorization: "Bearer " + this.token, "User-Agent": "garmrr",
        ...(body && {"Content-Type": "application/json"})}});
    const answer = await res.json().catch(() => null);
    if (res.ok) return answer;
    const details = (answer?.errors ?? []).map(e => e.message ?? e).filter(e => typeof e === "string");
    throw new GitHubError(res.status, [answer?.message ?? "GitHub did not answer", ...details].join(". "));
  }

  // GitHub leaves out fields the app may not read and names them in errors. The rest is still good.
  async graphql(query, variables) {
    const {data, errors = [], message} = await this.send("POST", "/graphql", {query, variables});
    if (!data || (errors.length && Object.values(data).every(value => value === null)))
      throw new GitHubError(errors[0]?.type === "NOT_FOUND" ? 404 : 502, errors[0]?.message ?? message ?? "GitHub did not answer");
    return {...data, refused: new Set(errors.filter(e => e.type === "FORBIDDEN").flatMap(e => e.path ?? []))};
  }

  async repositories() {
    const {installations} = await this.send("GET", "/user/installations?per_page=100");
    const found = await Promise.all(installations.map(async ({id}) => {
      const {repositories} = await this.send("GET", `/user/installations/${id}/repositories?per_page=100`);
      return repositories.filter(r => !r.archived).map(r => ({id: r.node_id, name: r.full_name, pushed: r.pushed_at ?? "", installation: id}));
    }));
    const all = found.flat().sort((a, b) => b.pushed.localeCompare(a.pushed));
    return {repositories: all.slice(0, MOST_REPOSITORIES), left: all.slice(MOST_REPOSITORIES).map(r => r.name)};
  }

  queue(ids) { return this.graphql(QUEUE, {ids}); }

  async pull(repo, number) {
    const [owner, name] = repo.split("/");
    const data = await this.graphql(PULL, {owner, name, number});
    if (!data.repository?.pullRequest) throw new GitHubError(404, "GitHub has no such pull request, or you cannot see it");
    return data;
  }

  async files(repo, number) {
    const files = [];
    for (let page = 1; files.length < MOST_FILES; page++) {
      const found = await this.send("GET", `/repos/${repo}/pulls/${number}/files?per_page=100&page=${page}`);
      files.push(...found);
      if (found.length < 100) break;
    }
    return files;
  }

  async head(repo, number) { return (await this.send("GET", `/repos/${repo}/pulls/${number}`)).head.sha; }
  review(repo, number, review) { return this.send("POST", `/repos/${repo}/pulls/${number}/reviews`, review); }
  comment(repo, number, body) { return this.send("POST", `/repos/${repo}/issues/${number}/comments`, {body}); }
  reply(repo, number, comment, body) { return this.send("POST", `/repos/${repo}/pulls/${number}/comments/${comment}/replies`, {body}); }
  merge(repo, number, sha, method) { return this.send("PUT", `/repos/${repo}/pulls/${number}/merge`, {sha, merge_method: method}); }
  async resolve(id, resolved) { await this.change(resolved ? RESOLVE : UNRESOLVE, {id}); }
  async view(id, path, viewed) { await this.change(viewed ? VIEWED : UNVIEWED, {id, path}); }

  async change(mutation, variables) {
    const {errors} = await this.send("POST", "/graphql", {query: mutation, variables});
    if (errors?.length) throw new GitHubError(errors[0].type === "FORBIDDEN" ? 403 : 422, errors[0].message);
  }
}
