import hmac
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

import yaml
from fastapi.testclient import TestClient

from garmrr.server.api.jobs import route
from garmrr.server.app import create_app
from garmrr.server.services import jobs


def render_env():
    service, = yaml.safe_load(Path("render.yaml").read_text())["services"]
    values = {item["key"]: item.get("value", "fixture" * 6) for item in service["envVars"]}
    return values | {"COORDINATOR_URL": "https://worker.invalid", "INSTALLATION_ID": "1, 5"}


class ApiTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch("garmrr.sandbox.fly.reap", new_callable=AsyncMock))

    def test_private_routes_and_readiness(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {**render_env(), "STATE_DB": tmp + "/jobs.db"}
        ), TestClient(create_app()) as client:
            self.assertEqual(client.get("/readyz").status_code, 200)
            for route in ("/review", "/answer", "/runs"):
                self.assertEqual(client.post(route, json={}).status_code, 404)
            self.assertEqual(client.post("/webhook", json={}).status_code, 404)

    async def test_signed_delivery_reaches_dispatch(self):
        env = render_env()
        message = dict(delivery="abc", timestamp=int(time.time()), event="pull_request",
                       payload=dict(action="opened", installation=dict(id=1),
                                    repository=dict(full_name="org/repo"),
                                    pull_request=dict(number=2, head=dict(sha="a"*40))))
        data = json.dumps(message).encode()
        sig = hmac.digest(env["QUEUE_SECRET"].encode(), data, "sha256").hex()
        with patch.dict(os.environ, env), \
                patch("garmrr.sandbox.fly.reap", new_callable=AsyncMock), \
                patch.object(jobs, "dispatch", side_effect=["pending","done"]) as start, TestClient(create_app()) as client:
            for code in (202, 200):
                res = client.post("/jobs", content=data, headers={"X-Garmrr-Signature":"sha256="+sig})
                self.assertEqual(res.status_code, code)
            self.assertEqual(start.await_args.args[1], (1,"org/repo",2,"review"))
            os.environ["INSTALLATION_ID"] = "7"
            self.assertEqual(client.post("/jobs", content=data, headers={"X-Garmrr-Signature":"sha256="+sig}).status_code, 200)
            self.assertEqual(start.await_count, 2)

    def test_startup_requires_an_installation_list(self):
        with patch.dict(os.environ, render_env() | {"INSTALLATION_ID": ""}), self.assertRaisesRegex(RuntimeError, "INSTALLATION_ID"):
            with TestClient(create_app()):
                pass


class RouteTests(unittest.TestCase):
    base = {"installation": {"id": 1}, "repository": {"full_name": "o/r"}}

    def test_route(self):
        pr_event = lambda action: dict(self.base, action=action, pull_request={"number": 7})
        self.assertEqual(route("pull_request", pr_event("synchronize"))[3], "review")
        self.assertEqual(route("pull_request", pr_event("closed"))[3], "closed")
        self.assertIsNone(route("pull_request", pr_event("edited")))
        self.assertIsNone(route("pull_request", dict(pr_event("opened"), installation=None)))
        for action, kind in (("resolved", "recount"), ("unresolved", "recount"), ("other", None)):
            self.assertEqual((route("pull_request_review_thread", pr_event(action)) or [None] * 4)[3], kind)
        comment = {"body": "/garmrr full", "author_association": "MEMBER", "user": {"type": "User"}}
        issue = dict(self.base, action="created", issue={"number": 7, "pull_request": {}}, comment=comment)
        self.assertEqual(route("issue_comment", issue), (1, "o/r", 7, "review"))
        outsider = dict(comment, author_association="NONE")
        self.assertIsNone(route("issue_comment", dict(issue, comment=outsider)))
        self.assertIsNone(route("issue_comment", dict(issue, issue={"number": 7})))
        chatter = dict(comment, body="why?", in_reply_to_id=3)
        reply = dict(self.base, action="created", pull_request={"number": 7}, comment=chatter)
        self.assertEqual(route("pull_request_review_comment", reply)[3], "comment")
        bot = dict(chatter, user={"type": "Bot"})
        self.assertIsNone(route("pull_request_review_comment", dict(reply, comment=bot)))
        self.assertIsNone(route("pull_request_review_comment", dict(reply, comment=dict(chatter, in_reply_to_id=None))))
        self.assertEqual(route("pull_request_review_comment", dict(reply, comment=dict(chatter, body="/garmrr now")))[3], "question")
        for body, kind in (("@garmrr why?", "question"), ("@garmrr full", "review")):
            self.assertEqual(route("pull_request_review_comment", dict(reply, comment=dict(chatter, body=body)))[3], kind)
        self.assertEqual(route("issue_comment", dict(issue, comment=dict(comment, body="@garmrr check errors")))[3], "question")
        self.assertIsNone(route("issue_comment", dict(issue, comment=dict(comment, body="I think that this is"))))
        late = dict(comment, body="I think that this is", type="question")
        self.assertEqual(route("issue_comment", dict(issue, comment=late))[3], "question")
        self.assertIsNone(route("issue_comment", dict(issue, comment=dict(late, author_association="NONE"))))
        self.assertIsNone(route("pull_request_review_comment", dict(reply, comment=dict(outsider, in_reply_to_id=3))))
