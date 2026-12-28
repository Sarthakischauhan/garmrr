"""What the agent can read and run for one review: a sandbox it was given, a local snapshot or only the diff."""

import asyncio
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path

from garmrr.agent.models.diff import changes, patch_lines
from garmrr.agent.settings import policy
from garmrr.agent.snapshot import Snapshot, resolve
from garmrr.agent.tools.files import RepoTools

NO_CONTEXT = "Repository context unavailable; reviewed patches only."
SANDBOX_LOST = "Sandbox unavailable for part of this review, findings may be missing"


class PatchCodebase:
    mode, tools, shell = "diff", (), None

    def __init__(self, patches, warning=None):
        self.lines, self.warning = patch_lines(patches), warning

    async def cite(self, path, revision, start, end):
        return {n: self.lines[path, revision, n] for n in range(start, end + 1) if (path, revision, n) in self.lines}


class Codebase:
    def __init__(self, text, tools=(), shell=None, lost=lambda: False, hosts=()):
        self.text, self.shell, self.lost, self.hosts = text, shell, lost, hosts
        self.tools, self.mode = ((), "shell") if shell else (tools, "tools")

    @property
    def warning(self):
        return SANDBOX_LOST if self.lost() else None

    async def cite(self, path, revision, start, end):
        lines = await self.text(path, revision)
        return dict(list(enumerate(lines, 1))[start - 1:end])


def local(pr):
    snapshot = pr.get("snapshot") or {}
    head = resolve(snapshot.get("head"))
    if head is None or not Path(head).is_dir():
        return None
    base, history = (resolve(snapshot[k]) if snapshot.get(k) else None for k in ("base", "history"))
    return Snapshot(head, base, exclude=tuple(pr.get("exclude") or ()), history=history)


def tools(snapshot):
    budget = policy()
    return RepoTools(snapshot, max_calls=budget.limits()["max_tool_calls"], max_bytes=budget.repository_bytes,
                     output_bytes=budget.tool_output_bytes).tools()


@asynccontextmanager
async def open_codebase(pr, files, sandbox=None):
    codebase = None
    try:
        if sandbox:
            await sandbox.open()
            codebase = Codebase(sandbox.text, shell=sandbox.bash, lost=lambda: sandbox.lost, hosts=sandbox.hosts)
        elif snapshot := local(pr):
            codebase = Codebase(partial(asyncio.to_thread, snapshot.text), tools(snapshot))
    except Exception as error:
        print("codebase unavailable", type(error).__name__, flush=True)
    wanted = sandbox or pr.get("snapshot")
    yield codebase or PatchCodebase(changes(files)[0], NO_CONTEXT if wanted else None)
