"""Give a session what it remembers and keep what it adds. Also saves its checkpoints to a private folder, if one is set."""

import asyncio
import os
import re
from pathlib import Path

from core_harness import NullPersistence, PersistenceAddon


class Journal(PersistenceAddon):
    def __init__(self, directory, memory=None):
        super().__init__(Checkpoints(directory, memory))


class Checkpoints(NullPersistence):
    def __init__(self, directory, memory=None):
        self.directory, self.memory = directory and Path(directory), memory

    def path(self, session_id):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", session_id):
            raise ValueError("Invalid session ID")
        return self.directory / f"{session_id}.checkpoints.jsonl"

    def append(self, checkpoint):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.path(checkpoint.session_id)
        with open(path, "a", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            stream.write(checkpoint.model_dump_json() + "\n")

    async def load_conversation(self, *, session_id):
        return self.memory.history if self.memory else []

    async def save_checkpoint(self, *, checkpoint):
        if self.directory:
            await asyncio.to_thread(self.append, checkpoint)
        if self.memory and checkpoint.status != "running":
            await self.memory.keep(checkpoint.messages)
