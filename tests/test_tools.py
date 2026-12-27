import asyncio
import io
import json
import os
import sqlite3
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

from evals.replay import write_tree
from garmrr.agent.settings import policy
from garmrr.agent.tools.files import RepoTools, resolve
from garmrr.server.adapters.github import snapshot
from garmrr.server.adapters.github.pull_request import PullRequest
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import pull_request, session

BASE = {
    "pricing.py": "def discount(total):\n    if total > 100:\n        return total * 0.1\n    return 0.0\n",
    "checkout.py": (
        "from pricing import discount\n\n\n"
        "def checkout(cart):\n"
        "    total = sum(cart)\n"
        "    return round(total - discount(total), 2)\n"
    ),
    "tests/test_checkout.py": "from checkout import checkout\n\n\ndef test_small():\n    assert checkout([5]) == 5\n",
    "secret/keys.py": "TOKEN = 'discount'\n",
    "README.md": "Pricing rules.\n",
}
HEAD = dict(
    BASE,
    **{
        "pricing.py": "def discount(total):\n    if total > 100:\n        return total * 0.1\n    return None\n",
        "coupons.py": "def apply(code):\n    return code.upper()\n",
        "logo.png": "\0PNG discount",
    },
)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.head = write_tree(self.root / "o__r/head", HEAD)
        self.base = write_tree(self.root / "o__r/base", BASE)

    def tools(self, **kw):
        kw.setdefault("exclude", ["secret/*"])
        return RepoTools(self.head, self.base, **kw)

    def test_schemas(self):
        tools = self.tools().tools()
        names = [t.name for t in tools]
        self.assertEqual(names, ["read_file", "search_code", "git_history"])
        for tool in tools:
            schema = tool.get_schema()["parameters"]
            self.assertEqual(schema["type"], "object")
            self.assertTrue(set(schema["required"]) <= set(schema["properties"]))
        read = tools[0]
        text = asyncio.run(read.execute(sink=None, args={"path": "pricing.py", "extra": 1}))
        self.assertIn("pricing.py@head:4:     return None", text)

    def test_read_file(self):
        t = self.tools()
        self.assertEqual(t.read_file("pricing.py", 4, 4), "pricing.py@head:4:     return None")
        self.assertEqual(t.read_file("./pricing.py", 4, 4, "base"), "pricing.py@base:4:     return 0.0")
        long = write_tree(self.root / "o__r/long", {"a.py": "x\n" * 900})
        text = RepoTools(long).read_file("a.py", 1, 900)
        self.assertEqual(len(text.splitlines()), 401)
        self.assertIn("continue with start_line=401", text)
        self.assertIn("past the end", t.read_file("pricing.py", 50))
        self.assertIn("not found", t.read_file("nope.py"))
        self.assertEqual(t.text("pricing.py", "base")[3], "    return 0.0")
        self.assertEqual((t.text("secret/keys.py", "head"), t.text("logo.png", "head")), ([], []))
        self.assertIn("unavailable", RepoTools(self.head).read_file("pricing.py", revision="base"))
        self.assertIn("revision", t.read_file("pricing.py", revision="main"))

    def test_search_code(self):
        for rg in ("/usr/bin/rg", None):
            with self.subTest(rg=rg), patch("garmrr.agent.tools.files.shutil.which", return_value=rg):
                t = self.tools()
                text = t.search_code("discount(")
                self.assertIn("checkout.py@head:6: ", text)
                self.assertIn("checkout.py@head:4- def checkout(cart):", text)
                self.assertIn("pricing.py@head:1: def discount(total):", text)
                self.assertNotIn("secret", text)
                self.assertNotIn("logo.png", text)
                self.assertIn("no matches", t.search_code("discount(", path_glob="tests/*"))
                regex = t.search_code(r"return (None|0\.0)", regex=True, revision="base")
                self.assertIn("pricing.py@base:4: ", regex)
                self.assertIn("error", t.search_code("(", regex=True))

    def test_exclusion_and_boundaries(self):
        t = self.tools()
        for path in ("secret/keys.py", "/etc/passwd", "../base/pricing.py", "a/../../x", ""):
            self.assertTrue(t.read_file(path).startswith("error:"), path)
        self.assertIn("not found", t.read_file("secret/keys.py"))
        self.assertIn("no matches", t.search_code("TOKEN"))
        self.assertIn("not found", t.git_history("secret/keys.py"))
        os.symlink(self.base / "pricing.py", self.head / "link.py")
        os.symlink(self.base, self.head / "linked")
        self.assertIn("symlink", t.read_file("link.py"))
        self.assertIn("symlink", t.read_file("linked/pricing.py"))
        self.assertNotIn("link", RepoTools(self.head).search_code("def discount"))
        self.assertIn("binary", t.read_file("logo.png"))
        big = write_tree(self.root / "o__r/big", {"big.py": "x = 1\n" * 200_000})
        self.assertIn("1 MB", RepoTools(big).read_file("big.py"))
        self.assertIn("no matches", RepoTools(big).search_code("x = 1"))

    def test_budget(self):
        t = self.tools(max_calls=2)
        t.read_file("pricing.py")
        t.read_file("nope.py")
        self.assertIn("budget exhausted", t.search_code("discount"))
        self.assertEqual(t.calls, 2)
        t = self.tools(max_bytes=60)
        self.assertIn("truncated", t.read_file("checkout.py"))
        self.assertIn("budget exhausted", t.read_file("pricing.py"))
        self.assertLessEqual(t.used, 60)

    def test_history(self):
        t = self.tools()
        self.assertEqual(t.git_history("pricing.py"), "history unavailable")
        path = self.root / "o__r/head.history.json"
        rows = [{"path": "pricing.py", "sha": f"{i:040x}", "date": "2026-12-01T00:00:00Z",
                 "message": f"fix: change {i}\n\nbody"} for i in range(12)]
        path.write_text(json.dumps(rows))
        text = self.tools(history=path).git_history("pricing.py")
        self.assertEqual(len(text.splitlines()), 10)
        self.assertEqual(text.splitlines()[0], "0000000000 2026-12-01 fix: change 0")
        self.assertIn("no recorded commits", self.tools(history=path).git_history("checkout.py"))

    def test_resolve(self):
        with patch.dict(os.environ, SNAPSHOT_ROOT=str(self.root)):
            self.assertEqual(resolve("o__r/head"), self.head)
            os.symlink(self.head, self.root / "o__r/evil")
            (self.root / "o__r/head.history.json").write_text("[]")
            self.assertEqual(resolve("o__r/head.history.json"), self.root / "o__r/head.history.json")
            for bad in ("/etc", "o__r/../o__r/head", "o__r/missing", "o__r/evil", "", None, "o__r//head"):
                self.assertIsNone(resolve(bad), bad)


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
            tools = RepoTools(resolve(result["head"]), resolve(result["base"]),
                              history=resolve(result["history"]))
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
            if path.endswith(("/comments", "/reviews", "/reactions")):
                return httpx.Response(200, json=[])
            return httpx.Response(200, json=pr)

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("create table done(id text primary key)")
        snap = {"base": "o__r/base", "head": "o__r/abc", "history": "o__r/abc.history.json"}
        with (
            httpx.Client(base_url="https://e.org", transport=httpx.MockTransport(handle)) as api,
            patch.dict(os.environ, BOT_LOGIN="app[bot]", REPO_TOOLS=flag, EXECUTION_BACKEND=backend, SNAPSHOT_ROOT=root),
            patch("garmrr.server.services.review.prepare", return_value=snap) as prepare,
            patch("garmrr.server.services.session.review_files", return_value={"summary": "S", "comments": []}) as review,
        ):
            asyncio.run(pull_request.process(PullRequest(api, "o/r", 1), Reviews(db), pr, True))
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

    def test_review_is_traced_and_passes_the_sandbox(self):
        sandbox, pr = object(), {"title": "t", "review_id": "r1"}
        with patch("garmrr.agent.review", return_value={"summary": "S"}) as run, \
                patch("garmrr.agent.session.open_codebase", MagicMock()) as opened, \
                patch("garmrr.agent.session.span") as span:
            asyncio.run(session.review_files(pr, [], sandbox, None))
        opened.assert_called_once_with(pr, [], sandbox)
        self.assertEqual(run.call_args.args[1:], (pr, [], opened.return_value.__aenter__.return_value, None, None))
        self.assertEqual((span.call_args.args, span.call_args.kwargs), (("garmrr.review",), {"review_id": "r1"}))


if __name__ == "__main__":
    unittest.main()
