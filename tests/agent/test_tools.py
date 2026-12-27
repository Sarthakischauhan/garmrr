import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evals.replay import write_tree
from garmrr.agent.snapshot import Snapshot, resolve
from garmrr.agent.tools.files import RepoTools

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

    def tools(self, history=None, **limits):
        return RepoTools(Snapshot(self.head, self.base, exclude=["secret/*"], history=history), **limits)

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
        text = RepoTools(Snapshot(long)).read_file("a.py", 1, 900)
        self.assertEqual(len(text.splitlines()), 401)
        self.assertIn("continue with start_line=401", text)
        self.assertIn("past the end", t.read_file("pricing.py", 50))
        self.assertIn("not found", t.read_file("nope.py"))
        self.assertEqual(t.snapshot.text("pricing.py", "base")[3], "    return 0.0")
        self.assertEqual((t.snapshot.text("secret/keys.py", "head"), t.snapshot.text("logo.png", "head")), ([], []))
        self.assertIn("unavailable", RepoTools(Snapshot(self.head)).read_file("pricing.py", revision="base"))
        self.assertIn("revision", t.read_file("pricing.py", revision="main"))

    def test_search_code(self):
        for rg in ("/usr/bin/rg", None):
            with self.subTest(rg=rg), patch("garmrr.agent.snapshot.shutil.which", return_value=rg):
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
        self.assertNotIn("link", RepoTools(Snapshot(self.head)).search_code("def discount"))
        self.assertIn("binary", t.read_file("logo.png"))
        big = write_tree(self.root / "o__r/big", {"big.py": "x = 1\n" * 200_000})
        self.assertIn("1 MB", RepoTools(Snapshot(big)).read_file("big.py"))
        self.assertIn("no matches", RepoTools(Snapshot(big)).search_code("x = 1"))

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


if __name__ == "__main__":
    unittest.main()
