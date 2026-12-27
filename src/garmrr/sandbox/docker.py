"""A disposable container for a review whose source is on this host. No mounts and no host shell.

It starts with the first command. A command that asks for a fresh copy gets a new container.
"""

import asyncio
import io
import logging
import sys
import tarfile
import uuid
from contextlib import AsyncExitStack, asynccontextmanager

from garmrr.sandbox.shell import bounded

UPLOAD = 100_000_000


async def docker(*args, data=None):
    process = await asyncio.create_subprocess_exec(
        "docker", *args, stdin=asyncio.subprocess.PIPE if data else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await process.communicate(data)
    except BaseException:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise
    if process.returncode:
        raise RuntimeError(err.decode(errors="replace")[:500] or "Docker command failed")
    return out.decode(errors="replace")


@asynccontextmanager
async def docker_shell(data, budget):
    name = "garmrr-" + uuid.uuid4().hex
    try:
        await docker(
            "run", "--detach", "--rm", "--name", name, "--network=none",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--user=65534:65534", "--pids-limit=128", "--memory=1g", "--cpus=1",
            "--tmpfs=/tmp:rw,exec,nosuid,nodev,size=512m,mode=1777",
            "--log-driver=none", "python:3.12-slim", "sleep", str(budget.lifetime_seconds),
        )
        await docker(
            "exec", "-i", name, "sh", "-ec",
            "mkdir -p /tmp/review/base /tmp/review/head && "
            "tar --no-same-owner -xzf - -C /tmp/review", data=data,
        )

        async def execute(command):
            async with asyncio.timeout(budget.command_seconds + 4):
                return await docker(
                    "exec", "-w", "/tmp/review/head", name, *bounded(command, budget.command_seconds),
                )

        yield execute
    finally:
        original = sys.exception()
        try:
            await asyncio.shield(docker("rm", "-f", name))
        except (RuntimeError, OSError) as exc:
            if "No such container" not in str(exc):
                if original is None:
                    raise
                logging.getLogger(__name__).warning("Docker cleanup failed for %s", name, exc_info=True)


def archive(repository):
    entries = [(repository.locate(revision, name)[1], f"{revision}/{name}")
               for revision in ("base", "head") for name in repository.files(revision)]
    if repository.history and repository.history.is_file():
        entries.append((repository.history, "history.json"))
    stream = io.BytesIO()
    total = 0
    with tarfile.open(fileobj=stream, mode="w:gz") as bundle:
        for path, name in entries:
            total += path.stat().st_size
            if total > UPLOAD:
                raise ValueError("sandbox upload budget exceeded")
            bundle.add(path, arcname=name, recursive=False)
    return stream.getvalue()


class Sandbox:
    lost = False

    def __init__(self, limits, source):
        self.limits, self.source = limits, source
        self.remaining, self.run = limits.commands, None
        self.stack, self.lock = AsyncExitStack(), asyncio.Lock()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()

    async def open(self):
        return self

    async def text(self, path, revision):
        return await asyncio.to_thread(self.source.text, path, revision)

    async def bash(self, command, fresh=False):
        async with self.lock:
            if self.remaining == 0:
                raise RuntimeError("Sandbox command budget exhausted")
            if self.remaining is not None:
                self.remaining -= 1
            if fresh and self.run is not None:
                await self.stack.aclose()
                self.run = None
            if self.run is None:
                data = await asyncio.to_thread(archive, self.source)
                self.run = await self.stack.enter_async_context(docker_shell(data, self.limits))
            return await self.run(command)
