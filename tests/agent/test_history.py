"""What is saved of a session, what the next run gets back by its id, and what goes first when the context is full."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core_ai.types import Message
from core_harness import COMPACTED_CONTEXT_MARK

from garmrr.agent.history import Compactor, History, news


def run(name, calls=1):
    said = [Message(role="user", content=f"commit {name}")]
    for n in range(calls):
        call = {"id": f"{name}{n}", "type": "function", "function": {"name": "bash", "arguments": '{"command": "ls"}'}}
        said += [Message(role="assistant", content="", tool_calls=[call], provider_state={"id": name}),
                 Message(role="tool", content=f"output {name}{n} " + "x" * 9000, tool_call_id=f"{name}{n}")]
    return [*said, Message(role="assistant", content=f"{name} holds.")]


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "sessions"

    async def wake(self, *messages, number=2):
        """One run, saved after each message. Returns the history it started from."""
        session = History(self.folder, f"o/r:{number}")
        self.file = session.path(session.id)
        history = await session.load_conversation(session_id=session.id)
        said = [Message(role="system", content="rules"), *history]
        for message in messages:
            said.append(message)
            await session.save_conversation(session_id=session.id, messages=said)
        return history

    async def test_a_run_starts_from_everything_the_session_holds(self):
        self.assertEqual(await self.wake(*run("a")), [])
        self.assertEqual(await self.wake(*run("b")), run("a"))
        self.assertEqual(await self.wake(), run("a") + run("b"))
        self.assertEqual(await self.wake(number=3), [])

    async def test_the_file_is_private_and_only_added_to(self):
        await self.wake(*run("a"))
        before = self.file.read_text()
        await self.wake(*run("b"))
        self.assertTrue(self.file.read_text().startswith(before))
        self.assertEqual(self.file.read_text().count("output a0"), 1)
        self.assertEqual((self.file.stat().st_mode & 0o777, self.folder.stat().st_mode & 0o777), (0o600, 0o700))

    async def test_a_shortened_session_goes_on_from_the_short_version(self):
        await self.wake(*run("a"))
        session = History(self.folder, "o/r:2")
        history = await session.load_conversation(session_id=session.id)
        messages = [Message(role="system", content="rules"), *history, *run("b")]
        await session.save_conversation(session_id=session.id, messages=messages)
        short = await Compactor("commit b", "commit b, all rules").compact(messages, turn=1, context_limit=None, tokens_used=0, context_left=None)
        await session.save_conversation(session_id=session.id, messages=short)
        later = Message(role="assistant", content="More.")
        await session.save_conversation(session_id=session.id, messages=[*short, later])
        self.assertEqual(await self.wake(), [*short[1:], later])
        self.assertIn("output a0", self.file.read_text())

    async def test_a_line_that_a_crash_cut_short_is_skipped(self):
        await self.wake(*run("a"))
        with self.file.open("a") as file:
            file.write('{"message": {"role": "assis')
        with self.assertLogs("garmrr.agent.history", "WARNING"):
            await self.wake(*run("b"))
            self.assertEqual(await self.wake(), run("a") + run("b"))

    async def test_the_agent_works_when_nothing_can_be_saved(self):
        self.folder.write_text("not a folder")
        with self.assertLogs("garmrr.agent.history", "WARNING"):
            self.assertEqual(await self.wake(*run("a")), [])

    async def test_earlier_runs_go_first_and_the_current_message_never(self):
        async def shorten(messages):
            return await Compactor("commit now", "commit now, all rules").compact(messages, turn=1, context_limit=1000, tokens_used=0, context_left=0)

        rules = Message(role="system", content="rules")
        now = run("now", calls=50)
        first = await shorten([rules, *run("a"), *run("b"), *now])
        now[0] = Message(role="user", content="commit now, all rules")
        self.assertEqual((first[0], first[2:]), (rules, now))
        self.assertTrue(first[1].content.startswith(COMPACTED_CONTEXT_MARK))
        second = await shorten(first)
        self.assertIn(now[0], second)
        self.assertEqual(second[-1], now[-1])
        self.assertLess(len(json.dumps([m.model_dump() for m in second])), len(json.dumps([m.model_dump() for m in first])))

    def test_only_what_changed_is_said_again(self):
        first = dict(rules=["Be kind"], guidance={"AGENTS.md": "x"}, already_reported=[], patches=[], commit="a")
        told = [Message(role="user", content=json.dumps(first)), Message(role="user", content="Also look at locks"),
                Message(role="assistant", content='{"rules": ["Mine"]}')]
        self.assertEqual(news(first, []), first)
        self.assertEqual(news(first, told), dict(patches=[], commit="a"))
        later = dict(first, rules=[], commit="b")
        self.assertEqual(news(later, told), dict(rules=[], patches=[], commit="b"))
        told.append(Message(role="user", content=json.dumps(news(later, told))))
        self.assertEqual(news(later, told), dict(patches=[], commit="b"))
        self.assertEqual(news(first, told), dict(rules=["Be kind"], patches=[], commit="a"))


if __name__ == "__main__":
    unittest.main()
