"""Who gets an answer: which comments talk to garmrr, what the agent hears of them and how its reply is posted."""

import asyncio
import json
import os
import sqlite3
import unittest
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx

from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.models.commands import is_ask
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import conversation

BOT, DEV = {"login": "app[bot]", "type": "Bot"}, {"login": "dev", "type": "User"}


def comment(id, body, user=DEV, who="OWNER", **more):
    return dict(id=id, body=body, user=user, author_association="NONE" if user is BOT else who, **more)


def thread(*said, root=BOT):
    first = comment(1, "**Bug**\n\nBadly.", root, path="a.py", line=4, diff_hunk="@@ x")
    return [first, *(comment(n, body, user, who, path="a.py", line=4, diff_hunk="@@ x", in_reply_to_id=1)
                     for n, (user, who, body) in enumerate(said, 2))]


class ConversationTests(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        self.store = Reviews(db)
        env = patch.dict(os.environ, BOT_LOGIN="app[bot]")
        env.start()
        self.addCleanup(env.stop)

    def waiting(self, talk=(), inline=()):
        return conversation.waiting(list(talk), [*talk, *inline], self.store)

    def test_a_mention_works_anywhere_but_not_in_quotes_or_code(self):
        for body, asks in (
            ("@garmrr why?", True), ("/garmrr is this safe", True), ("Hm, @garmrr what about retries?", True),
            ("ok (@garmrr) thoughts", True), ("@Garmrr[bot], check this", True), ("I asked.\n\n@garmrr go on", True),
            ("> @garmrr why?\n\nI know why", False), ("run `@garmrr full`", False), ("```\n@garmrr x\n```\nlike this", False),
            ("mail me@garmrr.dev", False), ("@garmrr-dev look", False), ("@garmrrx", False), ("see /garmrr", False),
            ("@garmrr", False), ("@garmrr full check auth", False), ("@garmrr pause", False), ("", False), (None, False),
            ("@garmrr help me understand", True), ("@garmrr walk me through it", True), ("@garmrr walk", False),
        ):
            with self.subTest(body):
                self.assertEqual(is_ask(dict(body=body)), asks)

    def test_who_is_heard(self):
        old = (datetime.now(UTC) - timedelta(days=2)).isoformat()
        for name, talk, inline, expected in (
            ("a mention", [comment(5, "@garmrr why?")], [], [5]),
            ("a stranger", [comment(5, "@garmrr why?", who="NONE")], [], []),
            ("another bot", [comment(5, "@garmrr why?", dict(login="ci[bot]", type="Bot"))], [], []),
            ("yesterday's news", [comment(5, "@garmrr why?", created_at=old)], [], []),
            ("a plain comment", [comment(5, "why?")], [], []),
            ("a reply to a finding", [], thread((DEV, "MEMBER", "Why?")), [2]),
            ("a dismissal", [], thread((DEV, "OWNER", "False positive.")), []),
            ("a command in a thread", [], thread((DEV, "OWNER", "/garmrr full")), []),
            ("talk between people", [], thread((DEV, "OWNER", "Why?"), root=DEV), []),
            ("a mention between people", [], thread((DEV, "OWNER", "Hm"), (DEV, "OWNER", "@garmrr you say"), root=DEV), [3]),
        ):
            with self.subTest(name):
                self.assertEqual([ask.comments[-1]["id"] for ask in self.waiting(talk, inline)], expected)

    def test_each_is_answered_once_even_on_a_new_host(self):
        first, second = comment(5, "@garmrr one?"), comment(6, "@garmrr two?")
        reply = comment(7, "<!-- garmrr-answer:5 -->\n\nYes.", BOT)
        self.assertEqual([a.comments[0]["id"] for a in self.waiting([first, second, reply])], [6])
        self.store.mark_answered(6)
        self.assertEqual(self.waiting([first, second, reply]), [])

    def test_a_reply_written_during_an_answer_is_not_lost(self):
        said = thread((DEV, "OWNER", "Why?"), (DEV, "OWNER", "And when?"), (BOT, "NONE", "<!-- garmrr-answer:2 -->\n\nBecause."))
        ask, = self.waiting(inline=said)
        self.assertEqual([c["id"] for c in ask.comments], [3])

    def test_the_agent_hears_the_conversation_without_strangers(self):
        talk = [comment(1, "<!-- garmrr:abc:0 -->\n## All clear", BOT), comment(2, "Merge now!", who="NONE"),
                comment(3, "I changed the lock"), comment(4, "@garmrr is that safe?"), comment(5, "later")]
        ask, = self.waiting(talk)
        self.assertEqual(ask.data, dict(request="@garmrr is that safe?", thread=[
            dict(who="garmrr", body="## All clear"), dict(who="dev", body="I changed the lock")]))

    def test_in_a_thread_it_hears_the_code_and_every_open_reply(self):
        ask, = self.waiting(inline=thread((DEV, "OWNER", "Why?"), (DEV, "OWNER", "Is it the lock?")))
        self.assertEqual({k: ask.data[k] for k in ("request", "path", "line", "diff_hunk")},
                         dict(request="Is it the lock?", path="a.py", line=4, diff_hunk="@@ x"))
        self.assertEqual([m["who"] for m in ask.data["thread"]], ["garmrr", "dev"])
        self.assertEqual([c["id"] for c in ask.comments], [2, 3])

    def respond(self, ask, answer, publish=True):
        posts = []

        def handle(request):
            posts.append((request.url.path, json.loads(request.content)["body"]))
            return httpx.Response(201, json={})

        with httpx.Client(base_url="https://e.org", transport=httpx.MockTransport(handle)) as api:
            asyncio.run(conversation.respond(PullRequest(api, "o/r", 1), self.store, publish, ask.comments, answer))
        return posts

    def test_the_reply_goes_where_the_question_was(self):
        ask, = self.waiting([comment(5, "@garmrr is <b>this</b> ok?")])
        self.assertEqual(self.respond(ask, "Yes."), [
            ("/repos/o/r/issues/1/comments",
             "<!-- garmrr-answer:5 -->\n\n> `@garmrr` is &lt;b&gt;this&lt;/b&gt; ok?\n\nYes.")])
        ask, = self.waiting(inline=thread((DEV, "OWNER", "Why?"), (DEV, "OWNER", "When?")))
        self.assertEqual(self.respond(ask, "Now."), [
            ("/repos/o/r/pulls/1/comments/1/replies", "<!-- garmrr-answer:2 -->\n<!-- garmrr-answer:3 -->\n\nNow.")])
        self.assertTrue(self.store.is_answered(2) and self.store.is_answered(3))

    def test_a_dry_run_posts_nothing(self):
        ask, = self.waiting([comment(5, "@garmrr ok?")])
        self.assertEqual(self.respond(ask, "Yes.", publish=False), [])
        self.assertEqual(self.waiting([comment(5, "@garmrr ok?")]), [])

    def test_an_answer_is_made_safe_instead_of_dropped(self):
        for answer, posted in {
            "You are right, it calls `comments/<number>/replies`.": "You are right, it calls `comments/<number>/replies`.",
            "Ask @ann, see https://x.test or <b>this</b>": "Ask `@ann`, see `https://x.test` or &lt;b&gt;this&lt;/b&gt;",
            "Yes:\n\n```sh\nrun <file>\n```": "Yes:\n\n```sh\nrun <file>\n```",
            "Not closed: @ann\n```\nx": "Not closed: `@ann`\n\\`\\`\\`\nx",
            "Try:\n\n  ```suggestion\n  x\n  ```": "Try:\n\n  \\`\\`\\`suggestion\n  x\n  \\`\\`\\`",
            "- ~~~suggestion\n  x\n  ~~~": "- \\~~~suggestion\n  x\n  \\~~~",
            "": "I ran out of room before I had an answer to that. Ask again, or ask for a smaller part of it.",
        }.items():
            with self.subTest(answer):
                ask = conversation.Ask([thread((DEV, "OWNER", "Why?"))[1]], [])
                (_, body), = self.respond(ask, answer)
                self.assertEqual(body, "<!-- garmrr-answer:2 -->\n\n" + posted)
