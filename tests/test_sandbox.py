"""The hosted sandbox, with real git and a fake Sprite that keeps its disk in a temporary directory."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager, contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from sprites import NetworkError, NetworkPolicy
from sprites.exceptions import ExecError

from garmrr.agent import codebase
from garmrr.agent.session import review_files
from garmrr.agent.settings import SandboxLimits
from garmrr.sandbox import fly, sprites
from tests.fixtures import played


class Machine:
    def __init__(self, disk):
        self.disk, self.saved, self.log = Path(disk) / "live", {}, []
        self.policy = NetworkPolicy()

    def local(self, value):
        return str(value).replace(fly.HOME, str(self.disk))

    async def run(self, *args, timeout, cwd=None, **kwargs):
        if len(args) > 128 or any(len(str(a).encode()) > 8192 for a in args):
            raise ExecError("Fly rejects long arguments", 1, b"", b"")
        self.log.append(("run", *args))
        args = [sys.executable if a == "python3" else self.local(a) for a in args]
        done = await asyncio.to_thread(subprocess.run, args, cwd=cwd and self.local(cwd), capture_output=True, timeout=timeout)
        if done.returncode:
            raise ExecError(f"exit status {done.returncode}: {done.stderr[-500:]!r}", done.returncode, b"", done.stderr)
        return SimpleNamespace(stdout=done.stdout)

    def filesystem(self, _):
        sprite = self

        class Remote:
            def __truediv__(self, path):
                async def write(data):
                    sprite.log.append(("write", path.rsplit("/", 1)[-1], bool(sprite.policy.rules) and sprite.policy.rules[0].domain))
                    Path(sprite.local(path)).write_bytes(data)
                return SimpleNamespace(write_bytes=write)
        return Remote()

    async def update_network_policy(self, rules):
        self.policy = rules
        self.log.append(("network", *[r.domain for r in rules.rules]))

    async def get_network_policy(self):
        return self.policy

    async def create_checkpoint(self, comment):
        self.log.append(("checkpoint", (self.disk / "git-auth").exists()))
        self.saved["v1"] = (comment, shutil.copytree(self.disk, self.disk.parent / "v1", symlinks=True))
        return []

    async def list_checkpoints(self):
        return [SimpleNamespace(id=k, comment=c) for k, (c, _) in self.saved.items()]

    async def restore_checkpoint(self, key, timeout):
        self.log.append(("restore", key))

        async def later():
            await asyncio.sleep(0.2)
            shutil.rmtree(self.disk)
            shutil.copytree(self.saved[key][1], self.disk, symlinks=True)
        self.task = asyncio.create_task(later())
        return []


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.origin = self.tmp / "origin"
        self.git("init", "-q", "-b", "main", str(self.origin), cwd=self.tmp)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true")
        self.commit("first", {"a.py": "start\n", "private/key.txt": "hidden\n", ".gitattributes": "tests/** export-ignore\n",
                              "tests/run.sh": "#!/bin/sh\ncat a.py\n"})
        (self.origin / "tests/run.sh").chmod(0o755)
        self.base = self.commit("second", {"a.py": "base\n"})
        self.head = self.commit("Change a\n\nDetails", {"a.py": "head\n"})
        self.commit("later push", {"a.py": "later\n"})
        self.sprites, self.tokens = [], []

        @asynccontextmanager
        async def instance(seconds):
            import time
            with tempfile.TemporaryDirectory() as disk:
                self.sprites.append(Machine(disk))
                yield sprites.Sprite(self.sprites[-1], time.monotonic() + seconds)
                self.sprites[-1].log.append(("deleted",))

        self.enterContext(patch.object(fly, "create_sprite", instance))

    def git(self, *args, cwd=None):
        env = dict(os.environ, GIT_CONFIG_GLOBAL="/dev/null", GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
        return subprocess.run(["git", *args], cwd=cwd or self.origin, env=env, check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, message, tree):
        for name, text in tree.items():
            path = self.origin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    @contextmanager
    def token(self):
        self.tokens.append("minted")
        yield "ghs_secret"
        self.tokens.append("revoked")
        self.sprites[-1].log.append(("revoked",))

    def review(self, **kwargs):
        options = dict(exclude=["private/*"], paths=["a.py", "private/key.txt"], token=self.token) | kwargs
        found = fly.Sandbox(SandboxLimits(), "o/r", self.base, self.head, **options)
        self.assertEqual(found.source["url"], "https://github.com/o/r.git")
        found.source["url"] = "file://" + str(self.origin)
        return found

    async def test_clones_pinned_commits_and_history(self):
        async with self.review() as space:
            await space.open()
            disk = self.sprites[0].disk
            self.assertEqual((disk / "review/head/a.py").read_text(), "head\n")
            self.assertEqual((disk / "review/base/a.py").read_text(), "base\n")
            self.assertTrue(os.access(disk / "review/head/tests/run.sh", os.X_OK))
            self.assertFalse(list(disk.glob("review/*/private/key.txt")))
            self.assertFalse((disk / "repo.git").exists() or (disk / "git-auth").exists())
            entries = json.loads((disk / "review/history.json").read_text())
            self.assertEqual([(e["path"], e["message"]) for e in entries][:2], [("a.py", "Change a\n\nDetails"), ("a.py", "second")])
            self.assertEqual({e["path"] for e in entries}, {"a.py"})
            self.assertIn("Change a", await space.bash("cat ../history.json"))
        self.assertEqual(self.sprites[0].log[-1], ("deleted",))

    async def test_token_is_gone_and_network_closed_before_anything_runs(self):
        async with self.review() as space:
            await space.open()
            await space.bash("true")
        log = self.sprites[0].log
        order = [log.index(e) for e in (
            ("network", "github.com"), ("write", "git-auth", "github.com"), ("revoked",),
            ("network", "*"), ("checkpoint", False))]
        self.assertEqual(order, sorted(order))
        self.assertGreater(next(i for i, e in enumerate(log) if e[:2] == ("run", "bash")), order[-1])
        self.assertNotIn("ghs_secret", str(log))
        self.assertEqual(self.tokens, ["minted", "revoked"])

    async def test_input_longer_than_a_fly_argument(self):
        many = [f"src/module_{i}/file.py" for i in range(1000)]
        async with self.review(paths=["a.py", *many]) as space:
            await space.open()
            out = await space.bash("cat a.py\ntrue " + "x" * 30000 + "\n(exit 3) || exit 125")
            self.assertIn("head", out)
            self.assertTrue(out.endswith("exit=125\n"), out)

    async def test_commands_share_a_copy_until_one_asks_for_a_fresh_one(self):
        async with self.review() as space:
            await space.open()
            self.assertIs(await space.open(), space)
            self.assertIn("head\nbase\n", await space.bash("cat a.py ../base/a.py", fresh=True))
            await space.bash("for f in a.py ../base/a.py ../../guest.py; do echo forged > $f; done")
            self.assertIn("forged", await space.bash("cat a.py"))
            self.assertNotIn(("restore", "v1"), self.sprites[0].log)
            self.assertIn("head\nbase\n", await space.bash("cat a.py ../base/a.py", fresh=True))
            self.assertFalse(space.lost)
        self.assertEqual(len(self.sprites), 1)
        self.assertEqual(self.sprites[0].log.count(("restore", "v1")), 1)

    async def test_quotes_are_checked_against_github_not_the_sprite(self):
        asked = []

        def read(sha, path):
            asked.append((sha, path))
            return "real\nsecond\n" if path == "a.py" else None

        async with self.review(read=read) as space:
            await space.open()
            await space.bash("echo forged > a.py")
            code = codebase.Codebase(space.text, shell=space.bash)
            for _ in range(2):
                self.assertEqual(await code.cite("a.py", "head", 1, 3), {1: "real", 2: "second"})
            self.assertEqual(await code.cite("private/key.txt", "base", 1, 3), {})
            self.assertEqual(asked, [(self.head, "a.py")])
            self.assertNotIn(("restore", "v1"), self.sprites[0].log)

    async def test_failed_restore_never_returns_forged_code(self):
        async with self.review() as space:
            await space.open()
            await space.bash("echo forged > a.py")
            self.sprites[0].restore_checkpoint = AsyncMock(return_value=[])
            with patch.object(fly, "RESTORE_SECONDS", 0.5), self.assertRaises(TimeoutError):
                await space.bash("cat a.py", fresh=True)
            self.assertTrue(space.lost)
            with self.assertRaises(RuntimeError):
                await space.open()

    async def test_one_dropped_connection_does_not_lose_the_sandbox(self):
        async with self.review() as space:
            await space.open()
            run, dropped = self.sprites[0].run, NetworkError("timed out during opening handshake")

            async def drop(command):
                self.sprites[0].run = AsyncMock(side_effect=dropped)
                with self.assertRaises(NetworkError):
                    await space.bash(command)
                self.assertTrue(space.lost)

            await space.bash("echo forged > a.py")
            await drop("true")
            self.sprites[0].run = run
            self.assertIn("head", await space.bash("cat a.py", fresh=True))
            self.assertFalse(space.lost)
            await drop("true")
            with self.assertRaises(RuntimeError):
                await space.open()
            self.sprites[0].run = run
            self.assertIs(await space.open(), space)
            self.assertFalse(space.lost)
            await drop("true")
            self.sprites[0].run, space.sprite.deadline = AsyncMock(), 0
            with self.assertRaises(RuntimeError):
                await space.open()
            self.sprites[0].run.assert_not_called()
        self.assertEqual(len(self.sprites), 1)

    async def test_failed_clone_revokes_the_token_and_is_not_retried(self):
        async with self.review() as box:
            box.source["head"] = "0" * 40
            for _ in range(2):
                with self.assertRaises((ExecError, RuntimeError)):
                    await box.open()
            self.assertFalse((self.sprites[0].disk / "git-auth").exists())
        self.assertEqual(len(self.sprites), 1)
        self.assertEqual(self.sprites[0].log[-1], ("deleted",))

    def test_rejects_unpinned_or_odd_sources(self):
        for args in (("o/r", "main", "a" * 40), ("o/../r", "a" * 40, "a" * 40), ("https://evil/x", "a" * 40, "a" * 40)):
            with self.assertRaises(ValueError):
                fly.Sandbox(SandboxLimits(), *args)

    async def test_lost_sandbox_is_reported(self):
        async def warning(error, deadline):
            import time
            space = fly.Sandbox(SandboxLimits(), "o/r", "a" * 40, "b" * 40)
            machine = SimpleNamespace(run=AsyncMock(side_effect=error))
            space.sprite, space.checkpoint = sprites.Sprite(machine, time.monotonic() + deadline), "v1"

            async def live(model, system, data, tools, limits, **runtime):
                with self.assertRaises(Exception):
                    await tools[0].func(command="cat a.py")
                return dict(output_text="s")

            with played(live):
                return (await review_files(dict(title="t"), [], space, model="m"))["coverage"].get("warning")

        self.assertEqual(await warning(None, 0), codebase.SANDBOX_LOST)
        self.assertEqual(await warning(NetworkError("gone"), 60), codebase.SANDBOX_LOST)
        self.assertIsNone(await warning(ExecError("exit status 1", 1, b"", b""), 60))


if __name__ == "__main__":
    unittest.main()
