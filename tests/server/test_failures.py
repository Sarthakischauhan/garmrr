"""What happens once a job cannot succeed: the reason is logged and the pull request is told, once."""

import json
import os
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

import httpx

from garmrr.agent.agent import OutOfQuota, run
from garmrr.agent.models.text import out_of_quota, reason
from garmrr.server.adapters.coordinator import Lease
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import failures, jobs, threads

JOB, SHA = (1, "o/r", 2, "review"), "a" * 40
SPENT = "Your API key has reached its configured spend limit."


class Reports(unittest.TestCase):
    def setUp(self):
        self.pr = dict(state="open", draft=False, head={"sha": SHA})
        self.comments, self.refuse = [], False

    def report(self, delivery="d", sha=None, why=None, kind="review", publish="true"):
        def github(request):
            if request.url.path == "/repos/o/r/pulls/2":
                return httpx.Response(200, json=self.pr)
            self.assertEqual(request.url.path, "/repos/o/r/issues/2/comments")
            if request.method == "POST":
                if self.refuse:
                    return httpx.Response(502)
                self.comments.append(dict(json.loads(request.content), user={"login": "app[bot]"}))
            return httpx.Response(200, json=self.comments)

        @contextmanager
        def client(installation, transport=None):
            with httpx.Client(base_url="https://e.org", transport=httpx.MockTransport(github)) as api:
                yield api

        with patch.object(failures, "installation_client", client), \
                patch.dict(os.environ, BOT_LOGIN="app[bot]", PUBLISH=publish):
            failures.report((*JOB[:3], kind), delivery, sha, why)

    def test_each_delivery_is_reported_once(self):
        self.comments.append(dict(user={"login": "ann"}, body="<!-- garmrr-failed:d -->"))
        for delivery in ("d", "d", "next"):
            self.report(delivery)
        self.assertEqual(len(self.comments), 3)

    def test_the_comment_gives_the_reason_and_the_way_out(self):
        self.report("a", why="quota")
        self.report("b", why="something new")
        self.report("c", why="quota", kind="chat")
        quota, other, chat = (c["body"] for c in self.comments)
        self.assertIn("couldn't finish this review", quota)
        self.assertIn("out of quota", quota)
        self.assertIn("`/garmrr`", quota)
        self.assertIn("failed three times", other)
        self.assertNotIn("something new", other)
        self.assertIn("send the reply again", chat)

    def test_nobody_is_told_about_a_result_nobody_waits_for(self):
        self.report(publish="false")
        self.report(sha="b" * 40)
        for change in (dict(state="closed"), dict(draft=True)):
            self.pr.update(change)
            self.report()
            self.pr.update(state="open", draft=False)
        self.assertEqual(self.comments, [])

    def test_a_refused_comment_is_an_error(self):
        self.refuse = True
        with self.assertRaises(httpx.HTTPStatusError):
            self.report()


class Quota(unittest.IsolatedAsyncioTestCase):
    def test_provider_messages(self):
        for text in (SPENT, "You have no credits remaining. Add credits to continue using the API.",
                     "You exceeded your current quota, please check your plan and billing details.",
                     "Your credit balance is too low to access the Anthropic API."):
            self.assertTrue(out_of_quota(text), text)
        for text in ("Rate limit reached for gpt-6.1-terra. Try again in 2s.", "disk quota", "Review lease lost"):
            self.assertFalse(out_of_quota(text), text)

    def test_a_logged_reason_is_masked_short_and_on_one_line(self):
        with patch.dict(os.environ, SOME_TOKEN="hunter2hunter2"):
            text = reason(RuntimeError("bad hunter2hunter2\n" + "x" * 500))
        self.assertTrue(text.startswith("RuntimeError: bad REDACTED x"))
        self.assertLess(len(text), 330)
        self.assertNotIn("\n", text)

    async def test_only_a_quota_error_from_the_model_is_marked(self):
        for text, kind in ((SPENT, OutOfQuota), ("Bad request", RuntimeError)):
            with patch.dict(os.environ, OPENAI_API_KEY="unused"), \
                    patch("core_harness.CoreHarness.run", side_effect=RuntimeError(text)), \
                    self.assertRaises(RuntimeError) as caught:
                await run("openai:gpt-6.1-terra", "", {})
            self.assertIs(type(caught.exception), kind)

    async def test_a_reply_without_quota_fails_the_job(self):
        ann = dict(login="ann", type="User")
        comments = [dict(id=1, user={"login": "app[bot]"}, body="**Bug**", path="a.py"),
                    dict(id=2, in_reply_to_id=1, user=ann, author_association="OWNER", body="why?")]
        pr = dict(state="open", draft=False, title="t", head={"sha": SHA})
        with tempfile.TemporaryDirectory() as root, patch.dict(os.environ, BOT_LOGIN="app[bot]", STATE_DB=root + "/db"), \
                patch.object(threads, "current_code", return_value=None), jobs.connect() as db:
            for error in (OutOfQuota(SPENT), RuntimeError("Bad request")):
                with patch.object(threads.agent, "answer", side_effect=error):
                    run = threads.answer(PullRequest(None, "o/r", 2), Reviews(db), pr, True, comments)
                    if isinstance(error, OutOfQuota):
                        with self.assertRaises(OutOfQuota):
                            await run
                    else:
                        await run

    async def release(self, error):
        sent = []

        async def post(client, url, content, headers):
            sent.append(json.loads(content))
            return httpx.Response(200, json=dict(state="released"), request=httpx.Request("POST", url))

        async def handle(db, job):
            raise error

        with tempfile.TemporaryDirectory() as root, patch.object(httpx.AsyncClient, "post", post), \
                patch.dict(os.environ, STATE_DB=root + "/db", COORDINATOR_URL="https://c.invalid", QUEUE_SECRET="q"), \
                self.assertLogs(jobs.log) as logs:
            await jobs.execute(JOB, Lease(JOB, "d", None), handle)
        return sent[-1], logs.output[0]

    async def test_the_coordinator_learns_that_retrying_is_pointless(self):
        sent, line = await self.release(OutOfQuota(SPENT))
        self.assertEqual((sent["action"], sent["reason"]), ("release", "quota"))
        self.assertIn(SPENT, line)
        sent, line = await self.release(RuntimeError("Sprite expired"))
        self.assertEqual((sent["action"], sent["reason"]), ("release", None))
        self.assertIn("RuntimeError: Sprite expired", line)

    async def test_a_failed_job_ends_once_the_pull_request_knows(self):
        async def send(lease, action):
            lease.reason = "quota"
            return "failed"

        message = dict(delivery="d", event="pull_request", payload=dict(pull_request=dict(head=dict(sha=SHA))))
        with patch.object(Lease, "send", send), patch.object(failures, "report") as report:
            tasks = set()
            self.assertEqual(await jobs.dispatch(tasks, JOB, message, None), "done")
            report.assert_called_once_with(JOB, "d", SHA, "quota")
            report.side_effect = httpx.ConnectError("github down")
            with self.assertLogs(jobs.log):
                self.assertEqual(await jobs.dispatch(tasks, JOB, message, None), "failed")
            self.assertEqual(tasks, set())


if __name__ == "__main__":
    unittest.main()
