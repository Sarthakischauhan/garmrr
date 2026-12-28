"""The history of each session, saved and loaded by its id the way Symphony's coding agent does it: one JSONL file, only added to.

A line is one message, or the whole `context` when Symphony shortened what came before. Loading starts from the newest of those.
"""

import asyncio
import json
import logging
import os
import uuid
from pathlib import Path

from core_ai.content import text_from_content
from core_ai.types import Message
from core_harness import COMPACTED_CONTEXT_MARK, KeepDropPlan, KeepSystemRecentCompactor, NullPersistence

LASTING = {"title", "author", "description", "issues", "commits", "conversation", "rules", "guidance", "already_reported",
           "rejected_feedback"}
log = logging.getLogger(__name__)


def read(path):
    """What the model saw last. A line that a crash cut short is skipped."""
    context = []
    for line in path.read_bytes().splitlines() if path.is_file() else ():
        if not line:
            continue
        try:
            record = json.loads(line)
            if "context" in record:
                context = [Message.model_validate(m) for m in record["context"]]
            elif "message" in record:
                context.append(Message.model_validate(record["message"]))
        except (ValueError, TypeError):
            log.warning("Skipped a broken line in %s", path.name)
    return context


def news(data, messages):
    """The input without what the session was told before and still holds."""
    told = {}
    for message in messages:
        if message.role == "user":
            try:
                said = json.loads(text_from_content(message.content))
            except ValueError:
                continue
            if isinstance(said, dict):
                told.update(said)
    return {k: v for k, v in data.items() if k not in LASTING or k not in told or json.dumps(told[k]) != json.dumps(v)}


class History(NullPersistence):
    def __init__(self, folder, name=None):
        self.id = (uuid.uuid5(uuid.NAMESPACE_URL, name) if name else uuid.uuid4()).hex
        self.folder, self.saved = folder and Path(folder), []

    def path(self, session_id):
        return self.folder / f"garmrr-{session_id}.jsonl"

    async def load_conversation(self, *, session_id):
        if self.folder:
            try:
                self.saved = await asyncio.to_thread(read, self.path(session_id))
            except OSError as error:
                log.warning("Session not read after %s", type(error).__name__)
        return [*self.saved]

    async def save_conversation(self, *, session_id, messages):
        if self.folder:
            writing = asyncio.create_task(asyncio.to_thread(self.add, session_id, [m for m in messages if m.role != "system"]))
            try:
                await asyncio.shield(writing)
            except asyncio.CancelledError:
                await writing
                raise

    def add(self, session_id, messages):
        known = len(self.saved)
        if messages[:known] == self.saved:
            records = [dict(message=m.model_dump(exclude_none=True)) for m in messages[known:]]
        else:
            records = [dict(context=[m.model_dump(exclude_none=True) for m in messages])]
        if not records:
            return
        try:
            self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            with open(self.path(session_id), "a", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as file:
                file.write("\n" + "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records))
        except OSError as error:
            log.warning("Session not saved after %s", type(error).__name__)
            return
        self.saved = messages


class Compactor(KeepSystemRecentCompactor):
    """Symphony keeps the first message of a session. Here that is an old commit, so earlier runs go first and this one stays.

    The message of this run then becomes the `whole` input, because it left out what the earlier ones said.
    """

    def __init__(self, opening, whole):
        super().__init__()
        self.opening, self.whole = opening, whole

    def plan(self, messages, *, context_limit):
        start = next((n for n in range(len(messages) - 1, 0, -1) if messages[n].content in (self.opening, self.whole)), 1)
        earlier = messages[1:start]
        if all(text_from_content(m.content).startswith(COMPACTED_CONTEXT_MARK) for m in earlier):
            return super().plan(messages, context_limit=context_limit)
        current = messages[start].model_copy(update=dict(content=self.whole))
        return KeepDropPlan([messages[0]], [earlier], [[current, *messages[start + 1:]]])
