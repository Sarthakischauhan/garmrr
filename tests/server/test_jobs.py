import asyncio
import os
import tempfile
import threading
import unittest
from unittest.mock import patch

from garmrr.server.adapters import coordinator as lease
from garmrr.server.models.job import Job
from garmrr.server.services import jobs


class JobRunner(unittest.IsolatedAsyncioTestCase):
    async def test_claim_and_guard(self):
        tasks = set()
        job = Job(1, "org/repo", 2, "review")
        msg = dict(delivery="abc", event="issue_comment")
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, STATE_DB=root+"/db", REVIEW_WORKERS="1"):
            calls = []

            async def send(self_, action):
                calls.append(action)
                return {"claim":"claimed", "renew":"renewed", "finish":"done"}[action]

            async def handle(db, payload):
                self.assertEqual(payload, job)
                await lease.guard()

            with patch.object(jobs.Lease, "send", send):
                self.assertEqual(await jobs.dispatch(tasks, job, msg, handle), "pending")
                self.assertEqual(await jobs.dispatch(tasks, job, msg, handle), "pending")
                await asyncio.gather(*tasks)
            self.assertEqual(calls, ["claim","renew","finish"])

    async def test_a_comment_during_a_run_steers_it_and_stays_in_the_queue(self):
        tasks, claims, nudged = set(), [], []

        async def send(self_, action):
            claims.extend([self_.fields["delivery"]] if action == "claim" else [])
            return {"claim": "claimed", "renew": "renewed", "finish": "done"}[action]

        async def handle(db, job):
            nudged.append(await asyncio.to_thread(lease.active.get().nudged.wait, 5 if job.kind == "review" else 0))

        async def deliver(number, kind, delivery):
            return await jobs.dispatch(tasks, Job(1, "org/repo", number, kind), dict(delivery=delivery, event="issue_comment"), handle)

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, STATE_DB=root + "/db", REVIEW_WORKERS="1"), \
                patch.object(jobs.Lease, "send", send):
            self.assertEqual(await deliver(2, "review", "a"), "pending")
            self.assertEqual(await deliver(3, "question", "elsewhere"), "pending")
            self.assertFalse(next(iter(jobs.running.values())).nudged.is_set())
            self.assertEqual(await deliver(2, "question", "b"), "pending")
            await asyncio.gather(*tasks)
            self.assertEqual((claims, nudged, jobs.running), (["a"], [True], {}))
            await deliver(2, "question", "b")
            await asyncio.gather(*tasks)
        self.assertEqual((claims, nudged), (["a", "b"], [True, False]))

    async def test_stopping_the_server_unwinds_a_running_review(self):
        tasks, calls, started = set(), [], asyncio.Event()
        loop = asyncio.get_running_loop()

        async def send(self_, action):
            calls.append(action)
            return {"claim": "claimed", "renew": "renewed", "release": "released"}[action]

        async def handle(db, payload):
            loop.call_soon_threadsafe(started.set)
            try:
                await asyncio.sleep(30)
            finally:
                await asyncio.sleep(0.05)
                calls.append("cleaned up")

        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, STATE_DB=root + "/db", REVIEW_WORKERS="1"), \
                patch.object(jobs.Lease, "send", send):
            await jobs.dispatch(tasks, Job(1, "org/repo", 2, "review"), dict(delivery="abc", event="issue_comment"), handle)
            await asyncio.wait_for(started.wait(), 5)
            await asyncio.wait_for(jobs.stop(tasks), 5)
        self.assertEqual(calls, ["claim", "cleaned up", "release"])

    async def test_a_review_whose_thread_has_not_started_is_stopped_too(self):
        calls, gate, to_thread = [], threading.Event(), asyncio.to_thread

        async def send(self_, action):
            calls.append(action)
            return {"claim": "claimed", "renew": "renewed", "release": "released"}[action]

        async def handle(db, payload):
            await asyncio.sleep(0.5)
            calls.append("reviewed")

        async def late(run):
            await to_thread(lambda: (gate.wait(5), run()))

        tasks = set()
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, STATE_DB=root + "/db", REVIEW_WORKERS="1"), \
                patch.object(jobs.Lease, "send", send), patch.object(jobs.asyncio, "to_thread", late):
            await jobs.dispatch(tasks, Job(1, "org/repo", 2, "review"), dict(delivery="abc", event="issue_comment"), handle)
            await asyncio.sleep(0.05)
            asyncio.get_running_loop().call_later(0.05, gate.set)
            await asyncio.wait_for(jobs.stop(tasks), 5)
        self.assertEqual(calls, ["claim", "release"])
