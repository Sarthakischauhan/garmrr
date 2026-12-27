"""The sessions of the agent, saved the way Symphony saves its own: one JSONL file each, one message per line, only added to.

A pull request has one session. Each time the agent is woken adds a line with the commit and then its messages. The file keeps all
of it. What the model gets back leaves out whatever it can read again, such as diffs, files and the output of commands. What it
said, reported, withdrew and handed in stays, with how each of those ended.
"""

import asyncio
import json
import logging
import os
import time
import uuid
from pathlib import Path

from core_ai.content import text_from_content
from core_ai.types import Message
from core_harness import COMPACTED_CONTEXT_MARK, NullPersistence, bound_tool_result

KEPT = {"report", "finish", "spawn_agent", "message_agent"}
RESULT, SAID = 1500, 4000
IDLE = 30 * 86400
log = logging.getLogger(__name__)


def read(path):
    """Every time the agent was woken, oldest first. A line that a crash cut short is skipped."""
    entries = []
    for line in path.read_bytes().splitlines() if path.is_file() else ():
        try:
            record = json.loads(line)
            if "commit" in record:
                entries.append(dict(record, messages=[]))
            elif entries:
                entries[-1]["messages"].append(Message.model_validate(record["message"]))
        except (ValueError, KeyError, TypeError):
            if line:
                log.warning("Skipped a broken line in %s", path.name)
    return [entry for entry in entries if entry["messages"]]


def woken(entry, opening):
    try:
        data = json.loads(text_from_content(opening.content))
    except ValueError:
        data = {}
    told = dict(commit=entry.get("commit"), review=bool(data.get("review")), request=(data.get("ask") or {}).get("request"))
    return Message(role="user", content=json.dumps({"earlier": {k: v for k, v in told.items() if v}}, ensure_ascii=False))


def rest(entry):
    """One entry as the model gets it back."""
    opening, *messages = entry["messages"]
    kept, calls = [woken(entry, opening)], set()
    for message in messages:
        if message.role == "tool":
            if message.tool_call_id in calls:
                kept.append(short(message, RESULT))
        elif message.role == "user":
            kept.append(short(message, SAID))
        else:
            wanted = [c for c in message.tool_calls or () if (c.get("function") or {}).get("name") in KEPT]
            calls.update(c["id"] for c in wanted)
            if wanted or text_from_content(message.content).strip():
                signed = {id: data for id, data in (message.tool_call_metadata or {}).items() if id in calls}
                kept.append(message.model_copy(update=dict(
                    tool_calls=wanted or None, tool_call_metadata=signed or None, provider_state=None)))
    return kept


def short(message, most):
    return message.model_copy(update=dict(content=bound_tool_result(text_from_content(message.content), max_chars=most)))


def size(messages):
    return sum(len(m.model_dump_json(exclude_none=True)) for m in messages)


def recall(entries, room):
    """The newest entries that fit. The last one always does."""
    kept = []
    for entry in reversed(entries):
        messages = rest(entry)
        if kept and room is not None and size(messages) > room:
            break
        kept.insert(0, messages)
        room = room and max(1, room - size(messages))
    return [message for messages in kept for message in messages]


class Memory(NullPersistence):
    def __init__(self, folder, name=None, commit=None, room=None):
        self.id = (uuid.uuid5(uuid.NAMESPACE_URL, name) if name else uuid.uuid4()).hex
        self.folder, self.commit, self.room = folder and Path(folder), commit, room
        self.saved, self.commit_written = {}, False

    def path(self, session_id):
        return self.folder / f"garmrr-{session_id}.jsonl"

    async def load_conversation(self, *, session_id):
        return await asyncio.to_thread(self.load, session_id) if self.folder else []

    def load(self, session_id):
        try:
            for path in self.folder.glob("garmrr-*.jsonl"):
                if time.time() - path.stat().st_mtime > IDLE:
                    path.unlink(missing_ok=True)
            history = recall(read(self.path(session_id)), self.room)
        except OSError as error:
            log.warning("Session not read after %s", type(error).__name__)
            return []
        self.saved = {id(m): m for m in history}
        return history

    async def save_conversation(self, *, session_id, messages):
        new = [m for m in messages if id(m) not in self.saved and m.role != "system"
               and not text_from_content(m.content).startswith(COMPACTED_CONTEXT_MARK)]
        if self.folder and new:
            writing = asyncio.create_task(asyncio.to_thread(self.add, session_id, new))
            try:
                await asyncio.shield(writing)
            except asyncio.CancelledError:
                await writing
                raise

    def add(self, session_id, new):
        lines = [dict(message=m.model_dump(exclude_none=True)) for m in new]
        text = "".join(json.dumps(line, ensure_ascii=False) + "\n" for line in lines)
        if not self.commit_written:
            text = "\n" + json.dumps(dict(commit=self.commit)) + "\n" + text
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(self.path(session_id), "a", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
                file.write(text)
        except OSError as error:
            log.warning("Session not saved after %s", type(error).__name__)
            return
        self.commit_written = True
        self.saved |= {id(m): m for m in new}
