"""A model call that never ends must not hold up the reviews behind it."""

import asyncio
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core_ai import ModelRegistry
from core_ai.types import StreamEvent

from garmrr.agent.addons.watchdog import watched
from garmrr.agent.agent import run
from garmrr.agent.settings import RunPolicy

LIMIT = 0.2


class Provider:
    def __init__(self, *scripts):
        self.scripts, self.calls, self.closed = scripts, 0, 0

    async def stream(self, model, messages, tools=None, **options):
        script = self.scripts[min(self.calls, len(self.scripts) - 1)]
        self.calls += 1
        try:
            for step in script():
                if isinstance(step, StreamEvent):
                    yield step
                else:
                    await asyncio.sleep(step)
        finally:
            self.closed += 1

    async def aclose(self):
        pass


def text(words):
    return StreamEvent(type="text_delta", delta=words)


def answer():
    yield from (text("Done."), StreamEvent(type="done"))


def silent():
    yield 30


def endless():
    while True:
        yield from (text("um "), LIMIT / 10)


def limited():
    yield LIMIT * 0.6
    yield StreamEvent(type="retry", retry_after=LIMIT, retry_attempt=1, retry_reason="rate_limit")
    yield LIMIT * 1.5
    yield from answer()


class Watchdog(unittest.IsolatedAsyncioTestCase):
    async def run_session(self, *scripts, **options):
        self.provider, registry = Provider(*scripts), ModelRegistry()
        registry.register("fake", self.provider)
        self.log = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stderr(self.log):
            config = Path(folder) / "runs.yaml"
            config.write_text(f"model_call_seconds: {LIMIT}")
            with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(config)), \
                    patch("core_ai.build_default_registry", return_value=registry):
                return await run("fake:m", "", {}, **options)

    async def test_a_stuck_call_is_started_again(self):
        for stuck in (silent, endless):
            with self.subTest(stuck.__name__):
                record = await self.run_session(stuck, answer)
                self.assertEqual(record["output_text"], "Done.")
                self.assertEqual((self.provider.calls, self.provider.closed), (2, 2))
                self.assertIn("model retry 1: no complete answer in 0.2s", self.log.getvalue())

    async def test_a_session_that_stays_stuck_ends_with_what_it_found(self):
        record = await self.run_session(silent, outcome=lambda: "findings")
        self.assertEqual((record["stopped"], record["outcome"]), ("model_call_seconds", "findings"))
        self.assertEqual(self.provider.calls, 3)

    async def test_waiting_for_a_rate_limit_does_not_count(self):
        record = await self.run_session(limited)
        self.assertEqual((record["output_text"], self.provider.calls), ("Done.", 1))

    async def test_time_spent_by_the_caller_does_not_count(self):
        provider = Provider(lambda: (text("a"), LIMIT / 20, *answer()))
        seen = []
        async for event in watched(provider.stream, LIMIT)("m", []):
            seen.append(event.type)
            await asyncio.sleep(LIMIT * 1.2)
        self.assertEqual(seen, ["text_delta", "text_delta", "done"])

    def test_the_default_is_two_minutes(self):
        self.assertEqual(RunPolicy().model_call_seconds, 120)


if __name__ == "__main__":
    unittest.main()
