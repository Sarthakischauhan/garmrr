import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import patch

import httpx

from garmrr.cli import pull_request
from garmrr.server.adapters.github import auth
from garmrr.server.repositories.reviews import Reviews


class Local(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = "open"
        self.enterContext(patch.dict(os.environ, WEBHOOK_SECRET="hook"))
        self.enterContext(patch.object(auth, "app_token", return_value="t"))
        self.enterContext(patch.object(auth, "client", self.github))
        self.enterContext(patch.object(pull_request, "installation_client", self.github))

    def github(self, *_):
        def answer(request):
            if request.url.path == "/repos/me/shop/installation":
                return httpx.Response(200, json={"id": 5})
            if request.url.path == "/repos/me/shop/pulls/7":
                return httpx.Response(200, json={"state": self.state, "head": {"sha": "a" * 40}})
            return httpx.Response(404)
        return httpx.Client(base_url="https://github.invalid", transport=httpx.MockTransport(answer))

    def test_links(self):
        for link in ("https://github.com/me/shop/pull/7", "https://github.com/me/shop/pull/7/files?w=1", "me/shop#7"):
            self.assertEqual(pull_request.find(link), (5, "me/shop", 7))
        for link in ("https://evil.invalid/me/shop/pull/7", "me/shop", "me/shop#0", "me/other#7"):
            with self.assertRaises(SystemExit):
                pull_request.find(link)

    async def test_closed_pull_requests_cost_nothing(self):
        self.state = "closed"
        with patch.object(pull_request.pull_request, "handle") as handle, patch.object(httpx, "post") as post:
            with self.assertRaises(SystemExit):
                await pull_request.review("me/shop#7")
            with self.assertRaises(SystemExit):
                pull_request.send("me/shop#7", "http://edge/webhook")
        handle.assert_not_called()
        post.assert_not_called()

    async def test_review_is_a_dry_run_that_can_be_repeated(self):
        seen = []

        async def handle(db, job):
            seen.append((job, os.environ["PUBLISH"], os.environ["EXECUTION_BACKEND"], os.environ["STATE_DB"]))
            with Reviews(db).run("path", "sha") as record:
                record["status"] = "dry_run"

        with patch.object(pull_request.pull_request, "handle", handle):
            for _ in range(2):
                report = await pull_request.review("me/shop#7", sandbox="docker")
                self.assertEqual(report["status"], "dry_run")
            await pull_request.review("me/shop#7", publish=True)
        self.assertEqual(seen[0][:3], ((5, "me/shop", 7, "review"), "false", "docker"))
        self.assertNotEqual(seen[0][3], seen[1][3])
        self.assertEqual(seen[2][1], "true")

    def test_send_signs_the_event(self):
        with patch.object(httpx, "post", return_value=httpx.Response(202)) as post:
            pull_request.send("me/shop#7", "http://edge/webhook")
        body, headers = post.call_args.kwargs["content"], post.call_args.kwargs["headers"]
        self.assertEqual(headers["X-Hub-Signature-256"], "sha256=" + hmac.new(b"hook", body, hashlib.sha256).hexdigest())
        self.assertEqual(json.loads(body)["pull_request"], {"number": 7, "head": {"sha": "a" * 40}})
        with patch.object(httpx, "post", return_value=httpx.Response(401)), self.assertRaises(SystemExit):
            pull_request.send("me/shop#7", "http://edge/webhook")
