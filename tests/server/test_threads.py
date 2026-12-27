import asyncio
import json
import os
import sqlite3
import unittest
from unittest.mock import patch

import httpx

from garmrr.agent import answer as answer_question
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import threads
from tests.fixtures import encode, pr


class ThreadTests(unittest.TestCase):
    def thread(self, *replies, root=1):
        bot = dict(id=root, body="Bug", path="a.py", diff_hunk="@@ x", user={"login": "app[bot]"})
        return [bot] + [
            dict(id=root + i, in_reply_to_id=root, body=b, author_association=a, user=u)
            for i, (u, a, b) in enumerate(replies, 1)
        ]

    def run_chat(self, comments, publish=True, answers=("It returns None.",), broken=False):
        posts = []

        def handle(req):
            if req.method == "GET":
                self.read = str(req.url)
                if broken:
                    return httpx.Response(502)
                return httpx.Response(200, json=dict(encode(b"\n".join(b"row %d" % n for n in range(1, 201))), type="file", encoding="base64"))
            posts.append(req)
            return httpx.Response(201, json={})

        db = sqlite3.connect(":memory:")
        with (
            httpx.Client(base_url="https://e.org", transport=httpx.MockTransport(handle)) as api,
            patch.dict(os.environ, BOT_LOGIN="app[bot]"),
            patch("garmrr.server.services.threads.agent.answer", side_effect=[*answers] * 2) as self.ask,
        ):
            for _ in range(2):
                asyncio.run(threads.answer(PullRequest(api, "o/r", 1), Reviews(db), pr, publish, comments))
        self.answered = [r[0] for r in db.execute("select id from answered")]
        db.close()
        return posts

    def test_trusted_reply(self):
        posts = self.run_chat(self.thread(({"login": "dev"}, "MEMBER", "Why?")))
        self.assertEqual([p.url.path for p in posts], ["/repos/o/r/pulls/1/comments/1/replies"])
        self.assertEqual(json.loads(posts[0].content), {"body": "It returns None."})
        sent = self.ask.call_args.args[1]
        self.assertEqual((sent["question"], sent["diff_hunk"]), ("Why?", "@@ x"))
        self.assertEqual([m["role"] for m in sent["thread"]], ["reviewer", "user"])
        self.assertEqual(self.ask.call_count, 1)
        self.assertTrue(self.read.endswith("/repos/o/r/contents/a.py?ref=abc"), self.read)
        self.assertTrue(sent["current_code"].startswith("1 row 1\n"))

    def test_answers_without_the_current_code(self):
        posts = self.run_chat(self.thread(({"login": "dev"}, "MEMBER", "Why?")), broken=True)
        self.assertEqual(len(posts), 1)
        self.assertIsNone(self.ask.call_args.args[1]["current_code"])

    def test_answers_see_the_code_around_an_outdated_comment(self):
        comments = self.thread(({"login": "dev"}, "MEMBER", "Fixed?"))
        comments[0].update(line=None, original_line=100)
        self.run_chat(comments)
        rows = self.ask.call_args.args[1]["current_code"].split("\n")
        self.assertEqual((rows[0], rows[-1]), ("40 row 40", "159 row 159"))

    def test_ignored(self):
        dev, bot = {"login": "dev"}, {"login": "app[bot]"}
        for replies in [
            [({"login": "x"}, "NONE", "Why?")],
            [(dev, "OWNER", "Why?"), (bot, "NONE", "Because.")],
            [(dev, "OWNER", "False positive.")],
            [(dev, "OWNER", "/garmrr update the verdict")],
            [({"login": "ci[bot]", "type": "Bot"}, "MEMBER", "Why?")],
        ]:
            with self.subTest(replies=replies):
                self.assertEqual(self.run_chat(self.thread(*replies)), [])
                self.assertEqual(self.ask.call_count, 0)

    def test_dry_run(self):
        posts = self.run_chat(self.thread(({"login": "d"}, "OWNER", "Why?")), False)
        self.assertEqual((posts, self.answered, self.ask.call_count), ([], [2], 1))

    def test_an_answer_is_made_safe_instead_of_dropped(self):
        for answer, posted in {
            "You are right, it calls `comments/<number>/replies`.": "You are right, it calls `comments/<number>/replies`.",
            "Ask @ann, see https://x.test or <b>this</b>": "Ask `@ann`, see `https://x.test` or &lt;b&gt;this&lt;/b&gt;",
            "Yes:\n\n```sh\nrun <file>\n```": "Yes:\n\n```sh\nrun <file>\n```",
            "Not closed: @ann\n```\nx": "Not closed: `@ann`\n\\`\\`\\`\nx",
            "Try:\n\n  ```suggestion\n  x\n  ```": "Try:\n\n  \\`\\`\\`suggestion\n  x\n  \\`\\`\\`",
            "- ~~~suggestion\n  x\n  ~~~": "- \\~~~suggestion\n  x\n  \\~~~",
            "": "I have no answer to this one.",
        }.items():
            with self.subTest(answer=answer):
                posts = self.run_chat(self.thread(({"login": "d"}, "OWNER", "Why?")), answers=(answer,))
                self.assertEqual(json.loads(posts[0].content)["body"], posted)

    def test_limit_and_errors(self):
        reply = ({"login": "d"}, "OWNER", "Why?")
        comments = [c for r in (1, 10, 20, 30) for c in self.thread(reply, root=r)]
        answers = (httpx.ConnectError("down"), "A", "B")
        posts = self.run_chat(comments, answers=answers)
        self.assertEqual(self.answered, [11, 21, 31])
        self.assertEqual(len(posts), 3)

    def test_agent_answer(self):
        record = {"output_text": "  It was wrong.  "}
        with patch("garmrr.agent.agent.run", return_value=record) as run:
            result = asyncio.run(answer_question("m:x", dict(question="Why?", thread=[{}], title="t")))
        self.assertEqual(result, "It was wrong.")
        self.assertNotIn("findings", run.call_args.args[1])
