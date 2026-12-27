"""Render's free disk disappears on restart. GitHub must be enough to never repeat work or comments."""

import asyncio
import json
import os
import sqlite3
import unittest
from contextlib import nullcontext
from unittest.mock import patch

import httpx

from garmrr.server.adapters.github import auth
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.models import presentation
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import pull_request, session

BOT, OWNER = {"login": "app[bot]"}, {"login": "dev"}
PULL = "/repos/o/r/pulls/1"
PATCH = "@@ -1 +1 @@\n-x\n+y"


class GitHub:
    def __init__(self):
        self.head, self.reviews, self.comments, self.inline, self.compared = "a" * 40, [], [], [], []
        self.refuse = False
        self.files = [{"filename": n, "patch": PATCH} for n in ("a.py", "b.py")]

    def say(self, body):
        self.comments.append(dict(id=len(self.comments) + 1, user=OWNER, author_association="OWNER", body=body))

    def __call__(self, request):
        path, post = request.url.path, request.method == "POST"
        body = json.loads(request.content) if post else None
        if path.endswith("/reactions"):
            return httpx.Response(200, json=[])
        if path == PULL + "/reviews":
            if post:
                self.reviews.append(dict(user=BOT))
                self.inline += [dict(c, id=len(self.inline) + n, user=BOT) for n, c in enumerate(body["comments"])]
            return httpx.Response(200, json=self.reviews)
        if path == "/repos/o/r/issues/1/comments":
            if post:
                self.comments.append(dict(id=len(self.comments) + 1, user=BOT, author_association="NONE", body=body["body"]))
                return httpx.Response(201, json=self.comments[-1])
            return httpx.Response(200, json=self.comments)
        if path.startswith("/repos/o/r/issues/comments/"):
            next(c for c in self.comments if c["id"] == int(path.rsplit("/", 1)[-1]))["body"] = json.loads(request.content)["body"]
            return httpx.Response(200, json={})
        if "/compare/" in path:
            self.compared.append(path.rsplit("/", 1)[-1])
            return httpx.Response(200, json={"status": "ahead", "files": [{"filename": "b.py"}]})
        if path == PULL + "/comments":
            if post:
                if self.refuse:
                    return httpx.Response(422)
                self.inline.append(dict(body, id=len(self.inline) + 100, user=BOT))
                return httpx.Response(201, json=self.inline[-1])
            return httpx.Response(200, json=self.inline)
        if path == PULL + "/files":
            return httpx.Response(200, json=self.files)
        if path == PULL:
            return httpx.Response(200, json=self.pr())
        return httpx.Response(404)

    def pr(self):
        return dict(title="t", draft=False, author_association="OWNER", state="open", head={"sha": self.head}, base={"sha": "c" * 40})


class RestartTests(unittest.TestCase):
    def setUp(self):
        self.github, self.reviewed = GitHub(), []

    def event(self, during=None, **env):
        async def review(pr, files, sandbox=None, seconds=None, found=None, **_):
            self.reviewed.append([f["filename"] for f in files])
            bug = dict(path="a.py", line=1, side="RIGHT", severity="high", body="**Breaks**")
            if during:
                await found(bug)
                during()
            return {"summary": "Change", "comments": [bug]}

        db = sqlite3.connect(":memory:")
        with httpx.Client(base_url="https://e.org", transport=httpx.MockTransport(self.github)) as api, \
                patch.dict(os.environ, BOT_LOGIN="app[bot]", **env), patch.object(session, "review_files", review):
            asyncio.run(pull_request.process(PullRequest(api, "o/r", 1), Reviews(db), self.github.pr(), True))
        db.close()

    def test_redelivery_does_not_review_or_post_again(self):
        self.event()
        self.event()
        self.assertEqual((len(self.reviewed), len(self.github.reviews)), (1, 1))

    def test_a_finding_is_posted_while_the_agent_still_works(self):
        def during():
            self.assertEqual([c["body"] for c in self.github.inline], [inline["body"]])
            self.assertIn("1 new bug so far", self.github.comments[-1]["body"])
            self.assertIn("Breaks", self.github.comments[-1]["body"])
            self.assertEqual(self.github.reviews, [])

        inline = presentation.inline(dict(path="a.py", line=1, side="RIGHT", severity="high", body="**Breaks**"))
        self.event(during)
        self.assertEqual((len(self.github.inline), len(self.github.reviews)), (1, 0))
        shown, = self.github.comments
        self.assertIn("1 open bug to fix before merging", shown["body"])
        self.assertNotIn("so far", shown["body"])

    def test_a_crash_after_a_live_finding_does_not_repeat_it(self):
        def crash():
            raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            self.event(crash)
        self.event(lambda: None)
        self.assertEqual((len(self.reviewed), len(self.github.inline), len(self.github.reviews)), (2, 1, 0))

    def test_a_refused_live_finding_goes_out_with_the_verdict(self):
        self.github.refuse = True
        self.event(lambda: self.assertEqual(self.github.inline, []))
        self.assertEqual((len(self.github.inline), len(self.github.reviews)), (1, 1))

    def test_nothing_is_posted_live_once_the_pull_request_moved_on(self):
        started = self.github.pr()
        for change in ({"head": {"sha": "b" * 40}}, {"draft": True}, {"state": "closed"}):
            with self.subTest(change), patch.object(self.github, "pr", side_effect=[started, *[started | change] * 9]):
                self.event(lambda: None)
                self.assertEqual((self.github.inline, self.github.reviews), ([], []))

    def test_a_review_from_before_the_overview_had_its_own_comment_counts(self):
        self.github.reviews.append(dict(user=BOT, body=f"<!-- garmrr:{self.github.head}:0 -->"))
        self.event()
        self.assertEqual(self.reviewed, [])

    def test_new_push_continues_from_the_last_posted_review(self):
        self.event()
        first, self.github.head = self.github.head, "b" * 40
        self.event()
        self.assertEqual(self.github.compared, [f"{first}...{'b' * 40}"])
        self.assertEqual(self.reviewed, [["a.py", "b.py"], ["b.py"]])
        self.assertEqual(len(self.github.inline), 1)

    def test_an_old_full_command_runs_once(self):
        self.github.say("/garmrr full")
        self.event()
        self.github.head = "b" * 40
        self.event()
        self.assertEqual(self.reviewed, [["a.py", "b.py"], ["b.py"]])
        self.github.say("/garmrr full")
        self.event()
        self.assertEqual(self.reviewed[-1], ["a.py", "b.py"])

    def test_help_is_answered_once(self):
        self.github.say("/garmrr help")
        self.event()
        self.event()
        self.github.say("/garmrr help")
        self.event()
        self.assertEqual(sum("garmrr-help" in c["body"] for c in self.github.comments), 2)

    def test_markers_from_other_people_are_ignored(self):
        self.github.reviews.append(dict(user=OWNER, body=f"<!-- garmrr:{self.github.head}:0 -->"))
        self.github.say(f"<!-- garmrr:{self.github.head}:0 -->")
        self.event()
        self.assertEqual(len(self.reviewed), 1)

    def test_a_large_pull_request_is_one_session_in_one_sandbox(self):
        made = []

        def sandbox(*args):
            made.append(args)
            return nullcontext()

        self.github.files = [{"filename": f"{n}.py", "patch": PATCH + "z" * 30000} for n in range(3)]
        with patch("garmrr.server.services.brief.fly.Sandbox", sandbox):
            self.event(EXECUTION_BACKEND="sprites", REPO_TOOLS="true")
        self.assertEqual(self.reviewed, [["0.py", "1.py", "2.py"]])
        (_, repository, base, head, _, paths, *_), = made
        self.assertEqual((repository, base, head, len(paths)), ("o/r", "c" * 40, "a" * 40, 3))


class AuthTests(unittest.TestCase):
    def setUp(self):
        self.seen = []
        self.enterContext(patch.object(auth, "app_token", return_value="jwt"))

        def respond(request):
            self.seen.append((request.method, request.url.path, request.headers["Authorization"],
                              json.loads(request.content or "null")))
            minted = sum(path.endswith("access_tokens") for _, path, *_ in self.seen)
            return httpx.Response(204 if request.method == "DELETE" else 200, json={"token": f"t{minted}"})
        self.transport = httpx.MockTransport(respond)

    def test_installation_token_is_replaced_before_it_expires(self):
        with auth.installation_client(1, self.transport) as api, patch.object(auth.time, "monotonic") as now:
            for now.return_value in (10_000, 10_000 + 49 * 60, 10_000 + 51 * 60):
                api.get("/x")
        self.assertEqual([s[2] for s in self.seen if s[1] == "/x"], ["Bearer t1", "Bearer t1", "Bearer t2"])

    def test_clone_token_is_scoped_and_always_revoked(self):
        with self.assertRaises(KeyError), auth.clone_token(1, "o/r", self.transport) as token:
            raise KeyError(token)
        self.assertEqual(self.seen, [
            ("POST", "/app/installations/1/access_tokens", "Bearer jwt", {"repositories": ["r"], "permissions": {"contents": "read"}}),
            ("DELETE", "/installation/token", "Bearer t1", None)])

    def test_installation_list(self):
        for value, expected in (("", True), ("*", True), ("1, 2", True), ("12", False)):
            with patch.dict(os.environ, INSTALLATION_ID=value):
                self.assertEqual(auth.allowed(1), expected, value)


if __name__ == "__main__":
    unittest.main()
