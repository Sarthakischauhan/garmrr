"""One Fly Sprite per pull request: clone the commits, then run what the agent wants.

PR code can use sudo in there, so nothing it touched is trusted. Code that garmrr quotes is read from GitHub instead. After the
clone it can only download, and only from the hosts in runs.yaml. Without any it has no network.
"""

import asyncio
import base64
import json
import logging
import re
from contextlib import AsyncExitStack, nullcontext, suppress
from fnmatch import fnmatchcase
from importlib.resources import files

from garmrr.sandbox.shell import bounded
from garmrr.sandbox.sprites import create_sprite, reap

HOME = "/home/sprite/garmrr"
CLONE_SECONDS = 300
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
        self.hosts, self.texts = limits.hosts, {}
        self.stack = AsyncExitStack()
        self.lock = asyncio.Lock()
        self.sprite = None
        self.ready = self.failed = False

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
            if not self.ready:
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
        await sprite.allow_network(*self.hosts, methods=["GET", "HEAD"])
        self.ready = True

    async def bash(self, command):
        async with self.lock:
            seconds = self.limits.command_seconds
            if len(command.encode()) > ARGUMENT:
                await self.sprite.write(HOME + "/command", command.encode())
                command = f". {HOME}/command"
            command = bounded(command, seconds, bool(self.hosts))
            return await self.sprite.run(*command, timeout=seconds + 4, cwd=HOME + "/review/head")


async def cleanup():
    while True:
        try:
            await reap()
        except Exception as exc:
            log.warning("Sprite cleanup unavailable: %s", type(exc).__name__)
        await asyncio.sleep(60)
