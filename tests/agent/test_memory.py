"""What is saved of a session, what the agent gets back of it, and what that leaves out."""

import json
import os
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core_ai.types import Message
from core_harness import COMPACTED_CONTEXT_MARK

from garmrr.agent import memory
from garmrr.agent.memory import Memory


def call(id, name, **args):
    return {"id": id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def work(word="race", output="x" * 9000):
    return [
        Message(role="user", content=json.dumps(dict(review=True, patches=["secret diff"], ask=dict(request="Look at locks")))),
        Message(role="assistant", content="", tool_calls=[call("1", "bash", command="ls"), call("2", "finish", review=word)],
                tool_call_metadata={"1": {"s": 1}, "2": {"s": 2}}, provider_state={"id": "old"}),
        Message(role="tool", content=output, tool_call_id="1"),
        Message(role="tool", content="refused: " + output, tool_call_id="2"),
        Message(role="assistant", content="", tool_calls=[call("3", "read_diff", path="a.py")]),
        Message(role="tool", content=output, tool_call_id="3"),
        Message(role="assistant", content="It holds."),
    ]


class MemoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory())) / "sessions"

    async def wake(self, commit, *messages, room=None):
        """One time the agent worked. Returns what it got back."""
        session = Memory(self.folder, "o/r:2", commit, room)
        self.file = session.path(session.id)
        history = await session.load_conversation(session_id=session.id)
        said = [Message(role="system", content="rules"), *history]
        for message in messages:
            said.append(message)
            await session.save_conversation(session_id=session.id, messages=said)
        return history

    async def test_what_can_be_read_again_is_left_out(self):
        await self.wake("old", *work())
        woken, reported, refused, said = await self.wake("new")
        self.assertEqual(json.loads(woken.content), {"earlier": {"commit": "old", "review": True, "request": "Look at locks"}})
        self.assertEqual([c["id"] for c in reported.tool_calls], ["2"])
        self.assertEqual((reported.tool_call_metadata, reported.provider_state), ({"2": {"s": 2}}, None))
        self.assertTrue(refused.content.startswith("refused: "))
        self.assertLessEqual(len(refused.content), memory.RESULT)
        self.assertEqual(said.content, "It holds.")

    async def test_the_file_is_private_and_gets_each_message_once(self):
        await self.wake("old", *work("before"))
        before = self.file.read_text()
        await self.wake("new", *work("after"), Message(role="user", content=COMPACTED_CONTEXT_MARK + " Dropped 3"))
        text = self.file.read_text()
        self.assertTrue(text.startswith(before))
        self.assertEqual([(e["commit"], e["messages"]) for e in memory.read(self.file)],
                         [("old", work("before")), ("new", work("after"))])
        self.assertEqual((self.file.stat().st_mode & 0o777, self.folder.stat().st_mode & 0o777), (0o600, 0o700))

    async def test_the_newest_work_wins_and_the_last_always_fits(self):
        for name in ("one", "two", "three"):
            await self.wake(name, *work(name))
        for room, commits in ((None, ["one", "two", "three"]), (5000, ["two", "three"]), (1, ["three"])):
            history = await self.wake("new", room=room)
            self.assertEqual([json.loads(m.content)["earlier"]["commit"] for m in history if m.role == "user"], commits)

    async def test_a_line_that_a_crash_cut_short_is_skipped(self):
        await self.wake("old", *work())
        with self.file.open("a") as file:
            file.write('{"message": {"role": "assis')
        await self.wake("next", *work())
        with self.assertLogs("garmrr.agent.memory", "WARNING"):
            self.assertEqual(len(await self.wake("new")), 8)

    async def test_the_agent_works_when_nothing_can_be_saved(self):
        self.folder.write_text("not a folder")
        with self.assertLogs("garmrr.agent.memory", "WARNING"):
            self.assertEqual(await self.wake("old", *work()), [])

    async def test_only_sessions_that_nobody_used_are_deleted(self):
        await self.wake("old", *work())
        stale, other = self.folder / "garmrr-stale.jsonl", self.folder / "notes.jsonl"
        for path in (stale, other):
            path.write_text("")
            os.utime(path, (time.time() - 31 * 86400,) * 2)
        self.assertEqual(len(await self.wake("new")), 4)
        self.assertEqual((stale.exists(), other.exists()), (False, True))
