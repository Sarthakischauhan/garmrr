"""What the agent gets back of its earlier work, and what it leaves out."""

import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from core_ai.types import Message
from core_harness import Checkpoint

from garmrr.agent import memory
from garmrr.agent.addons.journal import Checkpoints
from garmrr.agent.memory import Memory, pack


def call(id, name, **args):
    return {"id": id, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}


def work(word="race", output="x" * 9000):
    return [
        Message(role="user", content=json.dumps(dict(review=True, patches=["secret diff"], ask=dict(request="Look at locks")))),
        Message(role="assistant", content="", tool_calls=[call("1", "bash", command="ls"), call("2", "report", title=word)],
                tool_call_metadata={"1": {"s": 1}, "2": {"s": 2}}, provider_state={"id": "old"}),
        Message(role="tool", content=output, tool_call_id="1"),
        Message(role="tool", content="refused: " + output, tool_call_id="2"),
        Message(role="assistant", content="", tool_calls=[call("3", "read_diff", path="a.py")]),
        Message(role="tool", content=output, tool_call_id="3"),
        Message(role="assistant", content="It holds."),
    ]


class MemoryTests(unittest.IsolatedAsyncioTestCase):
    def remember(self, *log, room=None):
        self.saved = []

        async def save(entry):
            self.saved.append(entry)

        return Memory("1:o/r:2", log, save, "new", room)

    def test_what_can_be_read_again_is_left_out(self):
        woken, reported, refused, said = self.remember(pack("old", work())).history
        self.assertEqual(json.loads(woken.content), {"earlier": {"commit": "old", "review": True, "request": "Look at locks"}})
        self.assertEqual([c["id"] for c in reported.tool_calls], ["2"])
        self.assertEqual((reported.tool_call_metadata, reported.provider_state), ({"2": {"s": 2}}, None))
        self.assertTrue(refused.content.startswith("refused: "))
        self.assertLessEqual(len(refused.content), memory.RESULT)
        self.assertEqual(said.content, "It holds.")

    def test_the_newest_entries_win_and_the_last_always_fits(self):
        log = [pack(name, work(name)) for name in ("one", "two", "three")]
        commits = lambda room: [json.loads(m.content)["earlier"]["commit"]  # noqa: E731
                                for m in self.remember(*log, room=room).history if m.role == "user"]
        self.assertEqual(commits(None), ["one", "two", "three"])
        self.assertEqual(commits(5000), ["two", "three"])
        self.assertEqual(commits(1), ["three"])

    def test_a_broken_entry_does_not_stop_the_agent(self):
        with redirect_stdout(StringIO()) as out:
            kept = self.remember("not base64!", "bm90IGd6aXA=", pack("old", work())).history
        self.assertEqual((len(kept), out.getvalue().count("could not be read")), (4, 2))

    async def test_only_new_work_is_added_and_only_at_the_end(self):
        session = self.remember(pack("old", work("before")))
        store = Checkpoints(None, session)
        history = await store.load_conversation(session_id=session.id)
        messages = [Message(role="system", content="rules"), *history, *work("after")]
        for status in ("running", "cancelled"):
            await store.save_checkpoint(checkpoint=Checkpoint(session_id=session.id, turn=1, messages=messages, status=status))
        entry, = self.saved
        added = memory.unpack(entry)
        self.assertEqual((added["commit"], added["messages"]), ("new", work("after")))

    async def test_an_entry_that_is_too_long_loses_its_output(self):
        session = self.remember()
        whole = len(pack("new", work()))
        with patch.object(memory, "MOST", whole - 1):
            await session.keep(work())
        self.assertEqual([m.role for m in memory.unpack(self.saved[0])["messages"]], ["user", "assistant", "tool", "assistant"])

    def test_a_pull_request_keeps_its_name(self):
        self.assertEqual(self.remember().id, self.remember().id)
