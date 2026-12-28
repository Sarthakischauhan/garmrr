"""Both commits are downloaded, stripped of anything unsafe and handed to the agent."""

import asyncio
import io
import json
import os
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from garmrr.agent.settings import policy
from garmrr.agent.snapshot import Snapshot, resolve
from garmrr.agent.tools.files import RepoTools
from garmrr.server.adapters.github import snapshot
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import pull_request


def tarball(entries):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        top = tarfile.TarInfo("o-r-abc")
        top.type = tarfile.DIRTYPE
        archive.addfile(top)
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if isinstance(data, tuple):
                info.type, info.linkname = data
                archive.addfile(info)
            else:
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.seen = []

    def serve(self, req):
        self.seen.append(req.url.path)
        path = req.url.path
        if path.endswith("/tarball/" + "0" * 40):
            return httpx.Response(404)
        if path.endswith("/tarball/" + "a" * 40):
            return httpx.Response(302, headers={"Location": "https://codeload.example.org/o/r/" + "a" * 40})
        if "codeload" in str(req.url) or "/tarball/" in path:
            return httpx.Response(200, content=tarball([
                ("o-r-abc/src/app.py", b"print(1)\n"),
                ("o-r-abc/src/link.py", (tarfile.SYMTYPE, "/etc/passwd")),
                ("o-r-abc/src/hard.py", (tarfile.LNKTYPE, "o-r-abc/src/app.py")),
                ("o-r-abc/../escape.py", b"bad"),
                ("/abs.py", b"bad"),
                ("other/x.py", b"bad"),
                ("o-r-abc/secret/key.py", b"bad"),
                ("o-r-abc/big.bin", b"x" * 1_000_001),
            ]))
        if path.endswith("/commits"):
            name = req.url.params["path"]
            return httpx.Response(200, json=[{"sha": "f" * 40, "commit": {
                "message": f"fix: {name}", "committer": {"date": "2026-12-01T00:00:00Z"}}}])
        return httpx.Response(404)

    def prepare(self, base="a" * 40, head="b" * 40, changed=("src/app.py", "secret/key.py")):
        with httpx.Client(base_url="https://api.example.org", transport=httpx.MockTransport(self.serve)) as api:
            return snapshot.prepare(api, "o/r", base, head, list(changed), ["secret/*"], self.root)

    def test_prepare(self):
        result = self.prepare()
        self.assertEqual(result, {"base": "o__r/" + "a" * 40, "head": "o__r/" + "b" * 40,
                                  "history": "o__r/" + "b" * 40 + ".history.json"})
        head = self.root / result["head"]
        files = sorted(p.relative_to(head).as_posix() for p in head.rglob("*") if not p.is_dir())
        self.assertEqual(files, ["src/app.py"])
        self.assertFalse((self.root / "escape.py").exists() or (self.root / "o__r/escape.py").exists())
        self.assertEqual(sorted(p.name for p in (self.root / "o__r").iterdir()),
                         sorted(["a" * 40, "b" * 40, "b" * 40 + ".history.json"]))
        history = json.loads((self.root / result["history"]).read_text())
        self.assertEqual(history, [{"path": "src/app.py", "sha": "f" * 40, "date": "2026-12-01T00:00:00Z",
                                    "message": "fix: src/app.py"}])
        calls = len(self.seen)
        self.assertEqual(self.prepare(), result)
        self.assertEqual(len(self.seen), calls)
        with patch.dict(os.environ, SNAPSHOT_ROOT=str(self.root)):
            tools = RepoTools(Snapshot(resolve(result["head"]), resolve(result["base"]), history=resolve(result["history"])))
            self.assertIn("src/app.py@base:1: print(1)", tools.read_file("src/app.py", revision="base"))
            self.assertIn("fix: src/app.py", tools.git_history("src/app.py"))

    def test_failures(self):
        self.assertIsNone(self.prepare(head="c" * 40 + "/../x"))
        self.assertIsNone(self.prepare(base="0" * 40))
        with httpx.Client(base_url="https://api.example.org", transport=httpx.MockTransport(self.serve)) as api:
            self.assertIsNone(snapshot.prepare(api, "../r", "a" * 40, "b" * 40, [], [], self.root))
        with patch("garmrr.server.adapters.github.archive.MAX_FILES", 0):
            self.assertIsNone(self.prepare(head="d" * 40))
        self.assertEqual(list((self.root / "o__r").glob(".tmp-*")), [])

    def test_prune(self):
        folder = self.root / "o__r"
        for i in range(33):
            (folder / f"{i:040x}").mkdir(parents=True)
            os.utime(folder / f"{i:040x}", (i, i))
        self.prepare()
        names = {p.name for p in folder.iterdir() if p.is_dir()}
        self.assertEqual(len(names), 30)
        self.assertTrue({"a" * 40, "b" * 40} <= names)
        self.assertNotIn(f"{0:040x}", names)


class WorkerTests(unittest.TestCase):
    def run_worker(self, flag, backend="snapshot", root="/snapshots"):
        files = [{"filename": "a.py", "patch": "@@ -1 +1 @@\n-x\n+y"}]
        config = {"exclude": ["gen/*"]}
        pr = {"base": {"sha": "base"}, "title": "t", "draft": False, "author_association": "OWNER", "state": "open", "head": {"sha": "abc"}}

        def handle(req):
            path = req.url.path
            if req.method == "POST":
                return httpx.Response(201, json={})
            if path.endswith(".garmrr.json"):
                import base64
                body = base64.b64encode(json.dumps(config).encode()).decode()
                return httpx.Response(200, json={"size": 10, "content": body})
            if "/contents/" in path:
                return httpx.Response(404)
            if path.endswith("/files"):
                return httpx.Response(200, json=files)
            if path.endswith(("/comments", "/reviews", "/reactions", "/commits")):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=pr)

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table done(id text primary key)")
        snap = {"base": "o__r/base", "head": "o__r/abc", "history": "o__r/abc.history.json"}
        with (
            httpx.Client(base_url="https://e.org", transport=httpx.MockTransport(handle)) as api,
            patch.dict(os.environ, BOT_LOGIN="app[bot]", REPO_TOOLS=flag, EXECUTION_BACKEND=backend, SNAPSHOT_ROOT=root),
            patch("garmrr.server.services.brief.prepare", return_value=snap) as prepare,
            patch("garmrr.server.services.session.review_files", return_value={"summary": "S", "comments": []}) as review,
        ):
            asyncio.run(pull_request.wake(PullRequest(api, "o/r", 1), Reviews(db), pr, True))
        self.sandbox = review.call_args.args[2]
        return prepare, review.call_args.args[0]

    def test_flag(self):
        prepare, sent = self.run_worker("true")
        self.assertEqual(prepare.call_args.args[1:], ("o/r", "base", "abc", ["a.py"], ["gen/*"]))
        self.assertEqual(sent["snapshot"]["head"], "o__r/abc")
        self.assertEqual(sent["exclude"], ["gen/*"])
        prepare, sent = self.run_worker("false")
        prepare.assert_not_called()
        self.assertNotIn("snapshot", sent)
        self.assertEqual(sent["exclude"], ["gen/*"])

    def test_the_server_hands_over_a_container(self):
        self.run_worker("true")
        self.assertIsNone(self.sandbox)
        with tempfile.TemporaryDirectory() as root:
            for name in ("base", "abc"):
                (Path(root) / "o__r" / name).mkdir(parents=True)
                (Path(root) / "o__r" / name / "a.py").write_text(name)
            self.run_worker("true", "docker", root)
            self.assertEqual(asyncio.run(self.sandbox.text("a.py", "head")), ["abc"])
        self.assertEqual(self.sandbox.limits, policy().sandbox)


if __name__ == "__main__":
    unittest.main()
