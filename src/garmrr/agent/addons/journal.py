"""Save the checkpoints of each session to a private folder, if one is set."""

import asyncio
import os
import re
from pathlib import Path

from core_harness import NullPersistence, PersistenceAddon


class Journal(PersistenceAddon):
    def __init__(self, directory):
        super().__init__(Checkpoints(directory) if directory else None)


class Checkpoints(NullPersistence):
    def __init__(self, directory):
        self.directory = Path(directory)

    def path(self, session_id):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", session_id):
            raise ValueError("Invalid session ID")
        return self.directory / f"{session_id}.checkpoints.jsonl"

    def append(self, checkpoint):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = self.path(checkpoint.session_id)
        with open(path, "a", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            stream.write(checkpoint.model_dump_json() + "\n")

    async def save_checkpoint(self, *, checkpoint):
        await asyncio.to_thread(self.append, checkpoint)
