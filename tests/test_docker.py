import asyncio
import io
import os
import tarfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from garmrr.agent.settings import SandboxLimits
from garmrr.agent.tools.files import RepoTools
from garmrr.sandbox.docker import archive, docker_shell


def snapshot():
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
        for rev in ("base", "head"):
            entry = tarfile.TarInfo(rev + "/marker")
            entry.size = len(rev)
            bundle.addfile(entry, io.BytesIO(rev.encode()))
    return archive.getvalue()


class DockerTests(unittest.IsolatedAsyncioTestCase):
    async def test_boot_and_teardown(self):
        with patch("garmrr.sandbox.docker.docker", new_callable=AsyncMock) as cli:
            data = snapshot()
            async with docker_shell(data, SandboxLimits()) as run:
                await run("cat marker")
            start, upload, command, cleanup = cli.await_args_list
            self.assertIn("--network=none", start.args)
            self.assertEqual(upload.kwargs["data"], data)
            self.assertIn("/tmp/review/head", command.args)
            self.assertEqual(cleanup.args, ("rm", "-f", upload.args[2]))

    async def test_cleanup_does_not_mask_startup_error(self):
        with patch("garmrr.sandbox.docker.docker", side_effect=[RuntimeError("startup"), RuntimeError("cleanup")]), self.assertLogs("garmrr.sandbox.docker"):
            with self.assertRaisesRegex(RuntimeError, "startup"):
                async with docker_shell(snapshot(), SandboxLimits()):
                    self.fail()

    async def test_upload_failure(self):
        with patch("garmrr.sandbox.docker.docker", side_effect=["", RuntimeError("upload"), ""]) as cli:
            with self.assertRaisesRegex(RuntimeError, "upload"):
                async with docker_shell(snapshot(), SandboxLimits()):
                    self.fail()
            self.assertEqual(cli.await_args.args[:2], ("rm", "-f"))

    async def test_the_history_counts_towards_the_upload_limit(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for revision in ("base", "head"):
                (root / revision).mkdir()
                (root / revision / "a.py").write_text("x = 1\n")
            (root / "history.json").write_text("[]" + " " * 98)
            repo = RepoTools(root / "head", root / "base", history=root / "history.json")
            with patch("garmrr.sandbox.docker.UPLOAD", 112):
                with tarfile.open(fileobj=io.BytesIO(archive(repo))) as bundle:
                    self.assertEqual(bundle.getnames(), ["base/a.py", "head/a.py", "history.json"])
            with patch("garmrr.sandbox.docker.UPLOAD", 111), self.assertRaisesRegex(ValueError, "budget exceeded"):
                archive(repo)

    async def test_cancel(self):
        with patch("garmrr.sandbox.docker.docker", new_callable=AsyncMock) as cli:
            with self.assertRaises(asyncio.CancelledError):
                async with docker_shell(snapshot(), SandboxLimits()):
                    raise asyncio.CancelledError
            self.assertEqual(cli.await_args.args[:2], ("rm", "-f"))

    @unittest.skipUnless(os.getenv("GARMRR_DOCKER_TEST") == "1", "requires Docker Desktop")
    async def test_actual_container(self):
        async with docker_shell(snapshot(), SandboxLimits()) as run:
            result = await run("cat marker ../base/marker")
            self.assertEqual(result.strip(), "headbase\nexit=0")
            await run("touch previous")
        async with docker_shell(snapshot(), SandboxLimits()) as run:
            self.assertEqual((await run("test ! -e previous")).strip(), "exit=0")


if __name__ == "__main__":
    unittest.main()
