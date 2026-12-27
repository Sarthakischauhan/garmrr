"""One Fly Sprite per pull request: clone the commits, run what the agent wants, undo it before a proof.

PR code can use sudo in there, so nothing it touched is trusted. A checkpoint taken right after the
clone is restored when a command asks for a fresh copy. Checkpoints live outside the guest, so code inside cannot edit them.
"""

import asyncio
import base64
import json
import logging
import re
import time
from contextlib import AsyncExitStack, nullcontext, suppress
from fnmatch import fnmatchcase
from importlib.resources import files

from garmrr.sandbox.shell import bounded
from garmrr.sandbox.sprites import create_sprite, reap

HOME = "/home/sprite/garmrr"
CLONE_SECONDS = 300
RESTORE_SECONDS = 90
ARGUMENT = 7000
log = logging.getLogger(__name__)


class Sandbox:
    def __init__(self, limits, repository, base, head, exclude=(), paths=(), token=nullcontext, read=None):
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repository) or ".." in repository:
            raise ValueError("Invalid repository")
        if not all(re.fullmatch("[0-9a-f]{40,64}", sha) for sha in (base, head)):
            raise ValueError("Invalid revision")
        self.source = dict(url=f"https://github.com/{repository}.git", base=base, head=head,
                           exclude=list(exclude), paths=list(paths))
        self.limits, self.token, self.read = limits, token, read
        self.texts = {}
        self.stack = AsyncExitStack()
        self.lock = asyncio.Lock()
        self.sprite = self.checkpoint = None
        self.dirty = False
        self.failed = False

    async def text(self, path, revision):
        key = path, revision
        if key not in self.texts:
            hidden = any(fnmatchcase(path, p) for p in self.source["exclude"])
            found = None if hidden else await asyncio.to_thread(self.read, self.source[revision], path)
            self.texts[key] = (found or "").splitlines()
        return self.texts[key]

    @property
    def lost(self):
        return self.failed or bool(self.sprite and self.sprite.lost)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    async def open(self):
        async with self.lock:
            if self.sprite and self.sprite.lost and not self.failed:
                with suppress(Exception):
                    await self.sprite.run("true", timeout=10)
            if self.lost:
                raise RuntimeError("Sandbox is no longer available")
            if self.checkpoint is None:
                try:
                    await self.start()
                except BaseException:
                    self.failed = True
                    raise
        return self

    async def start(self):
        sprite = self.sprite = await self.stack.enter_async_context(create_sprite(self.limits.workspace_seconds))
        await sprite.run("mkdir", "-p", HOME)
        await sprite.write(HOME + "/guest.py", files("garmrr.sandbox").joinpath("guest.py").read_bytes())
        await sprite.write(HOME + "/request", json.dumps(self.source).encode())
        await sprite.allow_network("github.com")
        with self.token() as token:
            if token:
                basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
                await sprite.write(HOME + "/git-auth", (
                    f'[http "https://github.com/"]\n\textraheader = Authorization: Basic {basic}\n').encode())
            await sprite.run("python3", "-I", HOME + "/guest.py", timeout=CLONE_SECONDS)
        await sprite.allow_network()
        self.checkpoint = await sprite.checkpoint()

    async def bash(self, command, fresh=False):
        async with self.lock:
            if fresh and self.dirty:
                await self.undo()
            self.dirty = True
            seconds = self.limits.command_seconds
            if len(command.encode()) > ARGUMENT:
                await self.sprite.write(HOME + "/command", command.encode())
                command = f". {HOME}/command"
            return await self.sprite.run(*bounded(command, seconds), timeout=seconds + 4, cwd=HOME + "/review/head")

    async def undo(self):
        started = time.monotonic()
        try:
            await self.sprite.write(HOME + "/stale", b"")
            await self.sprite.restore(self.checkpoint, RESTORE_SECONDS)
            until = min(started + RESTORE_SECONDS, self.sprite.deadline)
            while not await self.sprite.succeeds("test", "!", "-e", HOME + "/stale", "-a", "-f", HOME + "/review/history.json"):
                if time.monotonic() >= until:
                    raise TimeoutError("Sprite restore did not finish")
                await asyncio.sleep(0.5)
            await self.sprite.allow_network()
        except Exception:
            self.failed = True
            raise
        self.dirty = False
        print("restored sprite elapsed_seconds", round(time.monotonic() - started, 2), flush=True)


async def cleanup():
    while True:
        try:
            await reap()
        except Exception as exc:
            log.warning("Sprite cleanup unavailable: %s", type(exc).__name__)
        await asyncio.sleep(60)
