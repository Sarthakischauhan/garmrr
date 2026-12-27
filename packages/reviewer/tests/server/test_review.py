import asyncio
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import httpx

from garmrr.agent.settings import policy
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.models import presentation
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import pull_request
from tests.fixtures import encode, files, finding, pr

POSTED = ["/repos/o/r/issues/1/comments", "/repos/o/r/pulls/1/reviews", "/repos/o/r/issues/comments/7"]


def overview(posts):
    return json.loads(posts[-1].content)["body"]


class ReviewTests(unittest.TestCase):
    def test_publish_separate_inline_threads_on_head(self):
        block = dict(finding, side="RIGHT", start_line=4, start_side="RIGHT")
        other = dict(finding, side="RIGHT", body="Another defect")
        posts = self.simulate("abc", True, comments=[
            dict(other, severity="medium"), dict(block, severity="high")])
        review = json.loads(posts[1].content)
        self.assertEqual(review["commit_id"], "abc")
        self.assertEqual(review["comments"], [
            presentation.inline(dict(block, severity="high")), presentation.inline(dict(other, severity="medium"))])
        self.assertIn("## 🐾 2 open bugs to fix before merging\n", overview(posts))
        self.assertIn("\nChange\n", overview(posts))
        self.assertNotIn("body", review)

    def test_files_the_agent_never_opened_count_as_skipped(self):
        many = [dict(files[0], filename=name) for name in ("a.py", "b.py", "c.py")]

        async def review(pr, sent, sandbox=None, seconds=None, found=None):
            return dict(summary="Adds a.", comments=[], unread=["b.py", "c.py"])

        with patch(__name__ + ".files", many):
            body = overview(self.simulate("abc", True, review=review))
        self.assertIn("Skipped 2 files", body)
        self.assertIn("Covers `abc`: 1 file\n", body)
        self.assertIn("some of this went unchecked", body)

    def test_a_review_that_stops_first_does_not_describe_the_change(self):
        async def review(model, pr, batch, *_, **runtime):
            return dict(summary="Stopped at tools before finishing.", stopped="tools", comments=[])

        body = overview(self.simulate("abc", True, review=review))
        self.assertNotIn("before finishing", body)
        self.assertIn("- Stopped at tools, showing what was found so far", body)

    def test_the_overview_says_what_the_review_used(self):
        usage = dict(prompt_tokens=100_000, completion_tokens=5_000, total_tokens=105_000)
        helper = dict(profile="scout", model="openai:gpt-5.4-mini", usage=dict(usage, cache_read_tokens=100_000))

        async def review(pr, sent, sandbox=None, seconds=None, found=None):
            return dict(summary="Adds a.", comments=[], session=dict(model="grok:grok-4.7", usage=usage, helpers=[helper]))

        shown, folded = overview(self.simulate("abc", True, review=review)).split("<details>")
        self.assertIn("\n- Used 200,000 input (50% cached) and 10,000 output tokens, about $0.26\n", folded)
        self.assertNotIn("tokens", shown)
        self.assertNotIn("tokens", overview(self.simulate("abc", True)))

    def test_uncapped_publication(self):
        posts = self.simulate("abc", True, found=17)
        self.assertEqual(len(json.loads(posts[1].content)["comments"]), 17)

    def test_repository_settings_reach_the_agent(self):
        scoped = [{"path": "*.py", "rules": ["Py."]}]
        config = {"min_severity": "high", "path_rules": scoped}
        posts = self.simulate("abc", True, config, 13)
        self.assertEqual(len(json.loads(posts[1].content)["comments"]), 13)
        sent = self.review.call_args.args[0]
        self.assertEqual((sent["rules"], sent["guidance"]), (["Py."], {}))
        self.assertEqual(sent["min_severity"], "high")

    def simulate(self, sha, publish, config=None, found=1, comments=None, review=None):
        posts = []

        def handle(req):
            if req.method in ("POST", "PATCH"):
                posts.append(req)
                return httpx.Response(201, json={"id": 7})
            if req.url.path.endswith("/comments"):
                return httpx.Response(200, json=[])
            if req.url.path.endswith(".garmrr.json") and config:
                return httpx.Response(200, json=encode(json.dumps(config).encode()))
            if "/contents/" in req.url.path:
                return httpx.Response(404)
            if req.url.path.endswith("/files"):
                return httpx.Response(200, json=files)
            if req.url.path.endswith("/reviews"):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=dict(pr, head={"sha": sha}))

        db = sqlite3.connect(":memory:")
        db.execute("create table done(id text primary key)")
        with (
            httpx.Client(
                base_url="https://example.org", transport=httpx.MockTransport(handle)
            ) as api,
            patch.dict(os.environ, BOT_LOGIN="app[bot]"),
            patch(
                "garmrr.server.services.session.review_files",
                side_effect=review,
                return_value={"summary": "Change", "comments": comments or [dict(finding, line=i + 1) for i in range(found)]},
            ) as self.review,
        ):
            for _ in range(2):
                asyncio.run(pull_request.process(PullRequest(api, "o/r", 1), Reviews(db), pr, publish))
        db.close()
        return posts

    def test_duplicate(self):
        self.assertEqual([p.url.path for p in self.simulate("abc", True)], POSTED)

    def test_stale(self):
        self.assertEqual({p.url.path for p in self.simulate("def", True)}, {POSTED[0]})

    def test_dry(self):
        self.assertEqual(len(self.simulate("abc", False)), 0)

    def bot(self, db, head="abc", issue=(), inline=(), compare=None, changed=files, refuse=None, eyes=(), now=None):
        posts, compared = [], []
        self.reactions = []

        def handle(req):
            path = req.url.path
            if path == "/graphql":
                return httpx.Response(404)
            if req.method in ("POST", "PATCH"):
                (self.reactions if path.endswith("/reactions") else posts).append((path, json.loads(req.content)))
                return httpx.Response(403 if refuse and path.endswith(refuse) else 201, json={"id": 7})
            if req.method == "DELETE":
                self.reactions.append((path, None))
                return httpx.Response(204)
            if path.endswith("/reactions"):
                added = [dict(id=8, content=body["content"], user={"login": "app[bot]"}) for at, body in self.reactions if at == path]
                return httpx.Response(200, json=[*eyes, *added])
            if path.endswith("/comments"):
                listed = issue if "issues" in path else inline
                return httpx.Response(200, json=list(listed))
            if "/compare/" in path:
                compared.append(path)
                return httpx.Response(200 if compare else 404, json=compare)
            if "/contents/" in path:
                return httpx.Response(404)
            if path.endswith("/files"):
                return httpx.Response(200, json=changed)
            if path.endswith("/reviews"):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=dict(pr, head={"sha": now or head}))

        with (
            httpx.Client(
                base_url="https://example.org", transport=httpx.MockTransport(handle)
            ) as api,
            patch.dict(os.environ, BOT_LOGIN="app[bot]"),
            patch(
                "garmrr.server.services.session.review_files",
                return_value={"summary": "Change", "comments": [finding]},
            ) as self.review,
        ):
            current = dict(pr, head={"sha": head})
            asyncio.run(pull_request.process(PullRequest(api, "o/r", 1), Reviews(db), current, True))
        self.compared = compared
        return posts

    def state(self, sha=None):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table done(id text primary key)")
        if sha:
            db.execute("create table reviewed(path text primary key, sha text)")
            db.execute("insert into reviewed values ('True:/repos/o/r/pulls/1', ?)", (sha,))
        return db

    def test_paused(self):
        db = self.state()
        said = [dict(id=1, body="/garmrr pause", author_association="OWNER")]
        self.assertEqual(self.bot(db, issue=said), [])
        said.append(dict(id=2, body="/garmrr", author_association="MEMBER"))
        self.assertEqual([p for p, _ in self.bot(db, issue=said)], POSTED)
        self.assertEqual(self.bot(db, head="def", issue=said), [])

    def test_a_command_inside_a_thread_starts_a_review(self):
        db = self.state()
        self.bot(db)
        reply = dict(id=9, path="a.py", body="/garmrr I pushed the fix", in_reply_to_id=1, author_association="OWNER")
        self.assertEqual(len(self.bot(db)), 0)
        posts = self.bot(db, inline=[reply])
        self.assertEqual([p for p, _ in posts], [POSTED[0], "/repos/o/r/pulls/1/comments/1/replies", *POSTED[1:]])
        self.assertIn("> I pushed the fix", posts[1][1]["body"])
        self.assertEqual(self.bot(db, inline=[reply]), [])

    def test_a_command_is_acknowledged(self):
        order = dict(id=5, body="/garmrr", author_association="OWNER")
        eyes = [("/repos/o/r/issues/comments/5/reactions", {"content": "eyes"})]
        for name, options, expected in (
            ("the newest one", dict(issue=[dict(order, id=4), order]), eyes),
            ("already done", dict(issue=[order], eyes=[dict(id=8, content="hooray", user={"login": "app[bot]"})]), []),
            ("from a stranger", dict(issue=[dict(order, author_association="NONE")]), []),
            ("only mentioned", dict(issue=[dict(order, body="nice /garmrr")]), []),
            ("in a thread", dict(inline=[dict(order, path="a.py", in_reply_to_id=1)]),
             [("/repos/o/r/pulls/comments/5/reactions", {"content": "eyes"})]),
            ("without the permission", dict(issue=[order], refuse="/reactions"), eyes),
        ):
            with self.subTest(name):
                self.assertEqual([p for p, _ in self.bot(self.state(), **options)], POSTED)
                self.assertEqual(self.reactions[:1], expected)

    def test_eyes_become_done_once_the_command_is_dealt_with(self):
        order = dict(id=5, body="/garmrr", author_association="OWNER")
        seen = dict(order, reactions={"eyes": 1})
        eyes = [dict(id=8, content="eyes", user={"login": "app[bot]"}), dict(id=9, content="eyes", user={"login": "dev"})]

        def swapped(id, kind="issues"):
            path = f"/repos/o/r/{kind}/comments/{id}/reactions"
            return [(path, {"content": "hooray"}), (path + "/8", None)]

        added = [("/repos/o/r/issues/comments/5/reactions", {"content": "eyes"})]
        for name, options, expected in (
            ("a new command", dict(issue=[order], eyes=()), added + swapped(5)),
            ("in a thread", dict(inline=[dict(seen, path="a.py")]), swapped(5, "pulls")),
            ("an older one that was interrupted", dict(issue=[dict(seen, id=4), seen]), swapped(4) + swapped(5)),
            ("one that asks for no review", dict(issue=[dict(seen, body="/garmrr pause")]), swapped(5)),
            ("done before", dict(issue=[order], eyes=[dict(eyes[0], content="hooray")]), []),
            ("eyes from someone else", dict(issue=[seen], eyes=eyes[1:]), added + swapped(5)),
            ("celebrated by someone else", dict(issue=[order], eyes=[dict(eyes[1], content="hooray")]), added + swapped(5)),
            ("new commits arrived", dict(issue=[seen], now="def"), []),
            ("without the permission", dict(issue=[seen], refuse="/reactions"), swapped(5)[:1]),
        ):
            with self.subTest(name):
                self.bot(self.state(), **{"eyes": eyes, **options})
                self.assertEqual(self.reactions, expected)

    def test_outsiders_need_a_collaborator(self):
        db = self.state()
        with patch.dict(pr, author_association="CONTRIBUTOR"):
            self.assertEqual(self.bot(db), [])
            said = [dict(id=1, body="/garmrr", author_association="NONE")]
            self.assertEqual(self.bot(db, issue=said), [])
            self.assertEqual(self.review.call_count, 0)
            said.append(dict(id=2, body="/garmrr", author_association="OWNER"))
            self.assertEqual([p for p, _ in self.bot(db, issue=said)], POSTED)
            self.assertEqual(self.bot(db, head="def", issue=said), [])

    def test_the_session_gets_the_time_that_is_left(self):
        limited = policy().model_copy(deep=True)
        limited.worker.review_seconds = 60
        for passed, seconds in ((10, 50), (70, None)):
            with patch("garmrr.server.services.session.policy", return_value=limited), \
                    patch("garmrr.server.services.review.time") as start, patch("garmrr.server.services.session.time") as now:
                start.monotonic.return_value, now.monotonic.return_value = 0, passed
                posts = self.bot(self.state())
            if seconds:
                self.assertEqual(self.review.call_args.args[3], seconds)
                self.assertEqual(len(posts[1][1]["comments"]), 1)
            else:
                self.review.assert_not_called()
                self.assertIn("Skipped 1 file", posts[-1][1]["body"])
                self.assertIn("Time limit reached", posts[-1][1]["body"])

    def test_incremental(self):
        two = files + [dict(files[0], filename="b.py")]
        ahead = {"status": "ahead", "files": [{"filename": "b.py"}, {"filename": "c"}]}
        db = self.state("0123456789")
        posts = self.bot(db, head="def", compare=ahead, changed=two)
        self.assertEqual(self.compared, ["/repos/o/r/compare/0123456789...def"])
        sent = self.review.call_args.args[1]
        self.assertEqual([f["filename"] for f in sent], ["b.py"])
        self.assertIn("changed since `0123456`", posts[-1][1]["body"])
        self.assertEqual(db.execute("select sha from reviewed").fetchone(), ("def",))
        forced = dict(ahead, status="diverged")
        for diff, said in [(forced, []), (ahead, ["/garmrr full"])]:
            issue = [dict(id=1, body=b, author_association="OWNER") for b in said]
            posts = self.bot(self.state("0"), "def", issue, compare=diff, changed=two)
            self.assertEqual(len(self.review.call_args.args[1]), 2)
            self.assertNotIn("changed since", posts[-1][1]["body"])

    def test_repeated_inline(self):
        mine = dict(finding, id=7, user={"login": "app[bot]"})
        posts = self.bot(self.state(), inline=[mine])
        self.assertEqual([p for p, _ in posts], [POSTED[0], POSTED[2]])
        posts = self.bot(self.state(), inline=[dict(mine, user={"login": "dev"})])
        self.assertEqual(posts[1][1]["comments"], [presentation.inline(finding)])

    def test_help(self):
        db = self.state()
        said = [
            dict(id=1, body="/garmrr help", author_association="OWNER"),
            dict(id=2, body="/garmrr help", author_association="NONE"),
        ]
        posts = self.bot(db, issue=said) + self.bot(db, issue=said)
        replies = [body for path, body in posts if "garmrr-help" in body.get("body", "")]
        self.assertEqual(len(replies), 1)
        self.assertIn("/garmrr pause", replies[0]["body"])

    def handle(self, job, allow=""):
        seen = []

        def respond(req):
            seen.append((req.method, req.url.path, req.headers["Authorization"]))
            if req.method == "POST":
                return httpx.Response(201, json={"token": "t1"})
            return httpx.Response(200, json=dict(pr, number=7))

        with (
            patch("garmrr.server.adapters.github.auth.app_token", return_value="jwt"),
            patch("garmrr.server.services.pull_request.process") as process,
            patch("garmrr.server.services.threads.answer") as answer,
            patch("garmrr.server.services.overview.recount") as self.recount,
            patch.dict(os.environ, INSTALLATION_ID=allow, PUBLISH="true"),
        ):
            asyncio.run(pull_request.handle(sqlite3.connect(":memory:"), job, httpx.MockTransport(respond)))
        return seen, process, answer

    def test_handle_review(self):
        seen, process, answer = self.handle((1, "o/r", 7, "review"))
        self.assertEqual(
            seen,
            [
                ("POST", "/app/installations/1/access_tokens", "Bearer jwt"),
                ("GET", "/repos/o/r/pulls/7", "Bearer t1"),
            ],
        )
        self.assertEqual(process.call_args.args[0].path, "/repos/o/r/pulls/7")
        self.assertEqual(process.call_args.args[2:], (dict(pr, number=7), True))
        answer.assert_not_called()
        self.recount.assert_not_called()

    def test_handle_a_resolved_conversation(self):
        _, process, answer = self.handle((1, "o/r", 7, "recount"))
        self.assertEqual((process.called, answer.called, self.recount.call_count), (False, False, 1))

    def test_a_failed_recount_is_retried_but_never_undoes_an_answer(self):
        with patch("garmrr.server.adapters.github.auth.app_token", return_value="jwt"), \
                patch("garmrr.server.services.overview.recount", side_effect=RuntimeError), \
                patch("garmrr.server.services.threads.answer") as answer, \
                patch.object(PullRequest, "diff_comments", return_value=[]), \
                patch.dict(os.environ, INSTALLATION_ID="1", PUBLISH="true"):
            api = httpx.MockTransport(lambda _: httpx.Response(200, json=dict(pr, token="t1")))
            asyncio.run(pull_request.handle(sqlite3.connect(":memory:"), (1, "o/r", 7, "chat"), api))
            answer.assert_called_once()
            with self.assertRaises(RuntimeError):
                asyncio.run(pull_request.handle(sqlite3.connect(":memory:"), (1, "o/r", 7, "recount"), api))

    def test_handle_chat(self):
        _, process, answer = self.handle((1, "o/r", 7, "chat"))
        process.assert_not_called()
        self.assertEqual(answer.call_args.args[0].path, "/repos/o/r/pulls/7")

    def test_allowlist(self):
        seen, process, _ = self.handle((1, "o/r", 7, "review"), allow="3, 2")
        self.assertEqual((seen, process.called), ([], False))
