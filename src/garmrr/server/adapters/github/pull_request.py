"""One pull request on GitHub. Everything garmrr reads from it or writes to it goes through here."""

import os

import httpx

from garmrr.agent.models.diff import notice
from garmrr.agent.models.text import reason
from garmrr.server.adapters.github.auth import pages
from garmrr.server.adapters.github.content import profile_paths, read

STATES = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED"}
THREADS = """query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    reviewThreads(first: 50, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { id isResolved resolvedBy { login } path line
        finding: comments(first: 1) { nodes {
          databaseId originalCommit { oid } author { login __typename } body diffHunk
          reactions(content: THUMBS_DOWN, first: 50) { nodes { user { login } } }
        } }
        replies: comments(last: 100) { nodes { author { login __typename } authorAssociation body } }
      }
    }
  } }
}"""
BLAME = """query($owner: String!, $name: String!, $sha: GitObjectID!, $path: String!) {
  repository(owner: $owner, name: $name) { object(oid: $sha) { ... on Commit {
    blame(path: $path) { ranges { startingLine endingLine commit { oid } } }
  } } }
}"""
ISSUES = """query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    closingIssuesReferences(first: 3) { nodes { number title body } }
  } }
}"""
RESOLVE = "mutation($thread: ID!) { resolveReviewThread(input: {threadId: $thread}) { thread { isResolved } } }"


def mine(items):
    return [item for item in items if (item.get("user") or {}).get("login") == os.environ["BOT_LOGIN"]]


class PullRequest:
    def __init__(self, api, repo, number):
        self.api, self.repo, self.number = api, repo, int(number)
        self.root = f"/repos/{repo}"
        self.path = f"{self.root}/pulls/{number}"
        self.issue = f"{self.root}/issues/{number}"


    def fetch(self):
        return self.api.get(self.path).raise_for_status().json()

    def text(self, sha, path):
        return read(self.api, self.root, sha, path)

    def profile_paths(self, sha):
        return profile_paths(self.api, self.root, sha)

    def is_current(self, sha):
        latest = self.fetch()
        return latest["state"] == "open" and latest["head"]["sha"] == sha

    def reviews(self):
        return list(pages(self.api, self.path + "/reviews"))

    def conversation(self):
        return list(pages(self.api, self.issue + "/comments"))

    def diff_comments(self):
        return list(pages(self.api, self.path + "/comments"))

    def reactions(self, comment):
        return pages(self.api, self.reactions_path(comment))

    def reactions_path(self, comment):
        kind = "pulls" if "path" in comment else "issues"
        return f"{self.root}/{kind}/comments/{comment['id']}/reactions"

    def files(self, base, head):
        files = list(pages(self.api, self.path + "/files"))
        for file in files:
            if said := notice(file):
                file["patch"] = said
        moved = [f for f in files if f.get("status") == "renamed" and not f.get("changes") and not f.get("patch")]
        if not moved:
            return files
        try:
            start = self.compare(base, head)["merge_base_commit"]["sha"]
            tree = self.api.get(f"{self.root}/git/trees/{start}", params={"recursive": 1}).raise_for_status().json()["tree"]
        except httpx.HTTPError as error:
            print(self.path, "renames not checked", type(error).__name__, flush=True)
            return files
        before = {item["path"]: item["sha"] for item in tree}
        for file in moved:
            if before.get(file["previous_filename"]) == file["sha"]:
                file["patch"] = f"renamed from {file['previous_filename']}, content unchanged"
        return files

    def compare(self, base, head):
        return self.api.get(f"{self.root}/compare/{base}...{head}").raise_for_status().json()

    def changed_since(self, since, sha):
        try:
            compare = self.compare(since, sha)
        except httpx.HTTPError:
            return None
        names = {f["filename"] for f in compare.get("files", [])}
        return names if compare.get("status") == "ahead" and len(names) < 300 else None

    def files_since(self, since, sha):
        try:
            compare = self.compare(since, sha)
        except httpx.HTTPError:
            return None
        files = compare.get("files", [])
        known = compare.get("status") in ("ahead", "identical") and len(files) < 300
        return files if known and all(f.get("patch") or not f.get("changes") for f in files) else None

    def commit_of(self, sha, path, line):
        owner, name = self.repo.split("/")
        try:
            data = self.graphql(BLAME, dict(owner=owner, name=name, sha=sha, path=path))
            ranges = data["repository"]["object"]["blame"]["ranges"]
            return next((r["commit"]["oid"] for r in ranges if r["startingLine"] <= line <= r["endingLine"]), None)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            print(self.path, "commit of a fix unknown", type(error).__name__, flush=True)
            return None

    def graphql(self, query, variables):
        answer = self.api.post("/graphql", json={"query": query, "variables": variables}).raise_for_status().json()
        if errors := answer.get("errors"):
            raise ValueError(errors[0].get("message") or "GraphQL error")
        return answer["data"]

    def commits(self):
        try:
            found = list(pages(self.api, self.path + "/commits"))
        except httpx.HTTPError as error:
            print(self.path, "commits unavailable", type(error).__name__, flush=True)
            return []
        return [f"{c['sha'][:7]} {c['commit']['message'][:600]}" for c in found[-30:]]

    def issues(self):
        owner, name = self.repo.split("/")
        try:
            found = self.graphql(ISSUES, dict(owner=owner, name=name, number=self.number))
            nodes = found["repository"]["pullRequest"]["closingIssuesReferences"]["nodes"]
            return [dict(number=i["number"], title=i["title"], body=(i["body"] or "")[:4000]) for i in nodes if i]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            print(self.path, "linked issues unavailable", type(error).__name__, flush=True)
            return []

    def threads(self):
        owner, name = self.repo.split("/")
        after = None
        while True:
            variables = dict(owner=owner, name=name, number=self.number, after=after)
            page = self.graphql(THREADS, variables)["repository"]["pullRequest"]["reviewThreads"]
            yield from page["nodes"]
            if not page["pageInfo"]["hasNextPage"]:
                return
            after = page["pageInfo"]["endCursor"]

    def can_write(self, login):
        response = self.api.get(f"{self.root}/collaborators/{login}/permission")
        return response.is_success and response.json().get("permission") in ("admin", "write")

    def available_labels(self, allowed, current):
        if not allowed:
            return []
        try:
            found = list(pages(self.api, self.root + "/labels"))
        except httpx.HTTPError as error:
            print(self.path, "labels unavailable", type(error).__name__, flush=True)
            return []
        skip = {label["name"] for label in current}
        return [dict(name=label["name"], description=(label.get("description") or "")[:200]) for label in found
                if label["name"] not in skip and (allowed is True or label["name"] in allowed)]


    def comment(self, body):
        return self.api.post(self.issue + "/comments", json={"body": body}).raise_for_status().json()

    def edit_comment(self, comment_id, body):
        self.api.patch(f"{self.root}/issues/comments/{comment_id}", json={"body": body}).raise_for_status()

    def react(self, comment, content):
        self.api.post(self.reactions_path(comment), json={"content": content}).raise_for_status()

    def unreact(self, comment, reaction):
        self.api.delete(f"{self.reactions_path(comment)}/{reaction['id']}").raise_for_status()

    def finding(self, sha, comment):
        return self.api.post(self.path + "/comments", json=dict(comment, commit_id=sha)).raise_for_status().json()

    def reply(self, comment_id, body):
        self.api.post(f"{self.path}/comments/{comment_id}/replies", json={"body": body}).raise_for_status()

    def resolve(self, thread):
        try:
            self.graphql(RESOLVE, {"thread": thread})
            return True
        except (httpx.HTTPError, ValueError) as error:
            print(self.path, "thread not resolved", reason(error), flush=True)
            return False

    def review(self, review, old):
        for comment in (c for c in review["comments"] if c.get("subject_type") == "file"):
            self.finding(review["commit_id"], comment)
        review = dict(review, comments=[c for c in review["comments"] if c.get("subject_type") != "file"])
        event = review["event"]
        if event == "COMMENT":
            self.withdraw(old, "Replaced by a newer review.")
        if not review["comments"] and (event == "COMMENT" or (old and old[-1]["state"] == STATES[event])):
            return event
        response = self.api.post(self.path + "/reviews", json=review)
        if response.status_code == 422 and event != "COMMENT":
            print(self.path, "GitHub refused", event, "so posting a comment instead", flush=True)
            return self.review(dict(review, event="COMMENT"), old)
        response.raise_for_status()
        return event

    def withdraw(self, reviews, message):
        for review in reviews:
            try:
                self.api.put(f"{self.path}/reviews/{review['id']}/dismissals", json={"message": message}).raise_for_status()
            except httpx.HTTPError as error:
                print(self.path, "could not withdraw", review["state"], type(error).__name__, flush=True)
                if review["state"] == "APPROVED":
                    raise

    def add_labels(self, names):
        if not names:
            return []
        try:
            self.api.post(self.issue + "/labels", json={"labels": names}).raise_for_status()
            return names
        except httpx.HTTPError as error:
            print(self.path, "labels not added", type(error).__name__, flush=True)
            return []
