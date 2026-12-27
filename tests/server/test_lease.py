import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from garmrr.server.adapters.coordinator import Lease, active, guard
from garmrr.server.services import jobs, pull_request


class LeaseTests(unittest.IsolatedAsyncioTestCase):
    async def test_expired_lease_blocks_publication(self):
        held = Lease((1, "a/b", 5, "review"), "x", None)
        held.send = AsyncMock(return_value="lost")
        token = active.set(held)
        try:
            with self.assertRaisesRegex(RuntimeError, "lease lost"):
                await guard()
        finally:
            active.reset(token)

    async def test_a_job_for_an_older_commit_ends_before_the_review(self):
        for leased, started in (("old", 0), ("new", 1), (None, 1)):
            lease = Lease((1, "o/r", 2, "review"), "d", leased)
            token = active.set(lease)
            try:
                with patch.dict(os.environ, PUBLISH="false"), patch.object(pull_request, "installation_client"), \
                        patch.object(pull_request.PullRequest, "fetch", return_value=dict(head=dict(sha="new"))), \
                        patch.object(pull_request, "wake", AsyncMock()) as wake:
                    await pull_request.handle(sqlite3.connect(":memory:"), (1, "o/r", 2, "review"))
            finally:
                active.reset(token)
            self.assertEqual((wake.await_count, lease.fields["sha"]), (started, leased or "new"))

    async def test_the_review_queue_learns_which_commit_is_reviewed(self):
        sent = []

        async def post(client, url, content, headers):
            sent.append(json.loads(content))
            return httpx.Response(200, json=dict(state="claimed", generation=1), request=httpx.Request("POST", url))

        lease = Lease((1, "o/r", 2, "chat"), "d", None)
        pr = dict(head=dict(sha="new"), base=dict(sha="old"), draft=True, state="open")
        token = active.set(lease)
        try:
            with patch.dict(os.environ, COORDINATOR_URL="https://worker.example", QUEUE_SECRET="q" * 32, PUBLISH="false"), \
                    patch.object(httpx.AsyncClient, "post", post), \
                    patch.object(pull_request, "installation_client"), patch.object(pull_request.PullRequest, "fetch", return_value=pr), \
                    patch.object(pull_request.PullRequest, "diff_comments", return_value=[]):
                await lease.send("claim")
                await pull_request.handle(sqlite3.connect(":memory:"), (1, "o/r", 2, "chat"))
                await lease.send("renew")
        finally:
            active.reset(token)
        self.assertEqual([(s["kind"], s["sha"]) for s in sent], [("chat", None), ("chat", "new")])

    async def test_the_agent_works_without_its_log(self):
        for answer in (httpx.Response(400), httpx.Response(200, json=dict(state="lost"))):
            async def post(client, url, content, headers):
                answer.request = httpx.Request("POST", url)
                return answer

            lease = Lease((1, "o/r", 2, "review"), "d", None)
            with patch.dict(os.environ, COORDINATOR_URL="https://worker.example", QUEUE_SECRET="q" * 32), \
                    patch.object(httpx.AsyncClient, "post", post), self.assertLogs("garmrr.server.adapters.coordinator", "WARNING"):
                self.assertEqual(await lease.recall(), [])
                await lease.remember("entry")

    async def run_with_renewals(self, outcomes=(), **state):
        calls, outcomes, sleep = [], list(outcomes), asyncio.sleep
        renewed = asyncio.Event()

        async def post(client, url, content, headers):
            action = json.loads(content)["action"]
            calls.append(action)
            outcome = outcomes.pop(0) if action == "renew" and outcomes else 200
            if action == "renew" and outcome == 200:
                renewed.set()
            if isinstance(outcome, Exception):
                raise outcome
            reply = {"claim": "claimed", "renew": "renewed", "finish": "done", "release": "released"}[action]
            return httpx.Response(outcome, json=dict(state=reply, generation=1), request=httpx.Request("POST", url))

        async def handle(db, job):
            await asyncio.wait_for(renewed.wait(), 5)
            calls.append("reviewed")

        lease = Lease((1, "o/r", 2, "review"), "d", None)
        with tempfile.TemporaryDirectory() as root, \
                patch.dict(os.environ, STATE_DB=root + "/db", COORDINATOR_URL="https://c.invalid", QUEUE_SECRET="q"), \
                patch.object(httpx.AsyncClient, "post", post), \
                patch("garmrr.server.adapters.coordinator.asyncio.sleep", lambda _: sleep(0.001)):
            await lease.send("claim")
            vars(lease).update(state)
            await jobs.execute((1, "o/r", 2, "review"), lease, handle)
        return calls

    async def test_coordinator_blips_do_not_cancel_a_review(self):
        calls = await self.run_with_renewals([httpx.ReadTimeout("blip"), 503])
        self.assertIn("reviewed", calls)
        self.assertEqual(calls[-1], "finish")
        self.assertNotIn("release", calls)

    async def test_retries_stop_before_the_lease_can_be_reclaimed(self):
        calls = await self.run_with_renewals([httpx.ReadTimeout("down")], until=0)
        self.assertEqual(calls, ["claim", "renew", "release"])

    async def test_rejected_renewal_is_not_retried(self):
        calls = await self.run_with_renewals([401])
        self.assertEqual(calls, ["claim", "renew", "release"])

    async def test_github_head_check_failure_does_not_cancel_a_review(self):
        def broken():
            raise httpx.ConnectError("github down")

        self.assertEqual((await self.run_with_renewals(current=broken))[-1], "finish")
