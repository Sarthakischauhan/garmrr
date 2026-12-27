import asyncio
import contextlib
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import unittest
from itertools import count
from pathlib import Path
from unittest.mock import patch

import httpx

from evals import compare, grade, import_git, replay, sync
from garmrr.agent import prompts
from garmrr.agent.models.diff import changes
from tests.fixtures import played

CASES = Path(__file__).resolve().parents[2] / "evals" / "cases"


def added(patch_text):
    rows, number = {}, None
    for row in patch_text.split("\n"):
        if match := re.match(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@$", row):
            number = int(match[1])
        elif row.startswith("+"):
            rows[number] = row[1:]
            number += 1
        elif row.startswith(" "):
            number += 1
    return rows


async def scripted(model, system, data, tools, limits, **runtime):
    path, rows = data["patches"][0]
    line, code = next((int(r.split(" ", 1)[0]), r.split(" +", 1)[1]) for r in rows
                      if r.split(" ", 1)[-1].startswith("+") and r.split(" +", 1)[1].strip())
    report = next(t for t in tools if t.name == "report")
    await report.execute(sink=None, args=dict(
        path=path, line=line, severity="high", happens="ordinary", title="Breaks callers", explanation="It changes.", fix="Undo it.",
        evidence=[dict(path=path, revision="head", line=line, code=code)]))
    return {
        "output_text": "Changes behavior",
        "tool_calls": [{"name": "read_file", "arguments": {"path": "x"}}],
        "usage": {"prompt_tokens": 2000, "completion_tokens": 400},
    }


def run(*argv):
    with patch.dict(os.environ), contextlib.redirect_stdout(io.StringIO()):
        return replay.main(list(argv))


def result(id="c", defects=(), findings=(), source="handmade", **extra):
    item = dict(id=id, source=source, defects=list(defects), findings=list(findings), error=None,
                latency=1.0, cost=0.1) | extra
    return dict(item, grade=grade.grade(item))


class Fixtures(unittest.TestCase):
    def test_suite(self):
        cases, digest = replay.load(CASES)
        self.assertGreaterEqual(len(cases), 10)
        tags = {t for c in cases for t in c["tags"]}
        self.assertLessEqual({"clean", "cross-file", "concurrency", "docs", "refactor", "guard"}, tags)
        self.assertEqual({"python", "typescript"} & tags, {"python", "typescript"})
        self.assertGreaterEqual(sum(not c["defects"] for c in cases), 4)
        self.assertTrue(any(c.get("split") == "heldout" for c in cases))
        self.assertEqual(len(digest), 64)

    def test_defects_on_added_lines(self):
        for case in replay.load(CASES)[0]:
            files = {f["filename"]: added(f["patch"]) for f in replay.changed_files(*replay.trees(case))}
            head = replay.trees(case)[1]
            for path, rows in files.items():
                lines = head[path].splitlines()
                for number, text in rows.items():
                    self.assertEqual(lines[number - 1], text, (case["id"], path, number))
            for defect in case["defects"]:
                for line in defect["lines"]:
                    self.assertIn(line, files[defect["path"]], (case["id"], defect["id"]))

    def test_unsafe_case(self):
        case = json.loads((CASES / "docs-only.json").read_text())
        for bad in ("../x", "/etc/passwd", "a//b"):
            with self.assertRaises(ValueError):
                replay.check(dict(case, head={bad: "x"}))
        with self.assertRaises(ValueError):
            replay.check(dict(case, id="../x"))


class Patches(unittest.TestCase):
    def test_hunks(self):
        base = {"a.py": "".join(f"{n}\n" for n in range(1, 21)), "gone.py": "x\n"}
        head = {"a.py": base["a.py"].replace("2\n", "two\n", 1).replace("18\n", "18\n18b\n"), "new.py": "a\nb\n"}
        files = {f["filename"]: f for f in replay.changed_files(base, head)}
        self.assertEqual(list(files), ["a.py", "gone.py", "new.py"])
        self.assertEqual(
            files["a.py"]["patch"],
            "@@ -1,5 +1,5 @@\n 1\n-2\n+two\n 3\n 4\n 5\n@@ -16,5 +16,6 @@\n 16\n 17\n 18\n+18b\n 19\n 20",
        )
        self.assertEqual(files["new.py"], {"filename": "new.py", "status": "added", "patch": "@@ -0,0 +1,2 @@\n+a\n+b"})
        self.assertEqual(files["gone.py"]["patch"], "@@ -1 +0,0 @@\n-x")
        self.assertEqual(added(files["a.py"]["patch"]), {2: "two", 19: "18b"})
        _, anchors = changes([files["a.py"]])
        self.assertEqual(anchors, {("a.py", 2, "LEFT"): 1, ("a.py", 2, "RIGHT"): 1, ("a.py", 19, "RIGHT"): 16})


class Grading(unittest.TestCase):
    defect = {"id": "d1", "path": "a.py", "lines": [10, 20]}

    def test_window(self):
        hit = lambda **f: grade.hits(dict(path="a.py", **f), self.defect)
        self.assertTrue(hit(line=12))
        self.assertTrue(hit(line=8))
        self.assertFalse(hit(line=13))
        self.assertFalse(hit(line=17))
        self.assertTrue(hit(line=18))
        self.assertFalse(hit(start_line=13, line=16))
        self.assertTrue(hit(start_line=13, line=18))
        self.assertTrue(hit(start_line=12, line=15))
        self.assertTrue(hit(start_line=3, line=8))
        self.assertFalse(hit(start_line=3, line=7))
        self.assertFalse(grade.hits(dict(path="b.py", line=10), self.defect))

    def test_duplicates_and_adjudication(self):
        other = {"id": "d2", "path": "a.py", "lines": [40]}
        findings = [dict(path="a.py", line=11), dict(path="a.py", line=19), dict(path="a.py", line=41),
                    dict(path="a.py", line=60), dict(path="a.py", line=70), dict(path="a.py", line=80)]
        verdicts = {("c", "a.py", 60): "correct", ("c", "a.py", 70): "incorrect", ("x", "a.py", 80): "incorrect"}
        item = dict(id="c", defects=[self.defect, other], findings=findings)
        graded = grade.grade(item, verdicts)
        self.assertEqual(
            [f["verdict"] for f in graded["findings"]],
            ["matched", "duplicate", "matched", "correct", "incorrect", "unadjudicated"],
        )
        self.assertEqual((graded["found"], graded["missed"]), (["d1", "d2"], []))
        overlap = dict(id="c", defects=[self.defect, dict(self.defect, id="d3")],
                       findings=[dict(path="a.py", line=10)] * 2)
        self.assertEqual(grade.grade(overlap)["found"], ["d1", "d3"])

    def test_adjudications_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "adj.json"
            path.write_text(json.dumps([{"case": "c", "path": "a.py", "line": 3, "verdict": "incorrect"}]))
            self.assertEqual(grade.adjudications(path), {("c", "a.py", 3): "incorrect"})
            path.write_text(json.dumps([{"case": "c", "path": "a.py", "line": 3, "verdict": "maybe"}]))
            with self.assertRaises(ValueError):
                grade.adjudications(path)
        self.assertEqual(grade.adjudications(None), {})

    def test_metrics(self):
        d = lambda i, line: {"id": i, "path": "a.py", "lines": [line]}
        f = lambda line: {"path": "a.py", "line": line}
        results = [
            result("one", [d("d1", 10), d("d2", 50)], [f(10), f(11), f(90)]),
            result("clean", [], [f(5)], latency=3.0, cost=0.3),
            result("bench", [d("d3", 10)], [], source="cr-bench", latency=5.0),
            result("broken", [d("d4", 1)], [], source="cr-bench", cost=0.2),
        ]
        results[3]["error"] = "ValueError: boom"
        verdicts = {("one", "a.py", 90): "correct", ("clean", "a.py", 5): "incorrect"}
        for r in results:
            r["grade"] = grade.grade(r, verdicts)
        m = grade.metrics(results)
        overall = m["overall"]
        self.assertEqual(overall["precision"], round(2 / 3, 4))
        self.assertEqual(overall["recall"], 0.25)
        self.assertEqual(overall["false_positives_per_pr"], round(1 / 3, 4))
        self.assertEqual(overall["duplicate_rate"], 0.25)
        self.assertEqual(overall["median_latency"], 3.0)
        self.assertEqual(overall["average_cost"], round(0.7 / 3, 4))
        self.assertEqual((overall["cases"], overall["reviewed"], overall["errors"], overall["clean"]), (4, 3, 1, 1))
        self.assertEqual((overall["adjudicated"], overall["unadjudicated"]), (3, 0))
        self.assertEqual(set(m["by_source"]), {"handmade", "cr-bench"})
        bench = m["by_source"]["cr-bench"]
        self.assertEqual((bench["recall"], bench["precision"], bench["false_positives_per_pr"]), (0, None, 0))
        self.assertIn("cr-bench", grade.table(m))


class Runner(unittest.TestCase):
    def test_tools_snapshot(self):
        seen = {}

        async def review(model, pr, files, *_):
            root = Path(os.environ["SNAPSHOT_ROOT"])
            seen.update(pr=pr, root=root, files=files)
            seen["head"] = (root / pr["snapshot"]["head"] / "billing/invoice.py").read_text()
            seen["base"] = (root / pr["snapshot"]["base"] / "billing/rates.py").read_text()
            seen["history"] = json.loads((root / pr["snapshot"]["history"]).read_text())
            seen["listing"] = sorted(
                str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()
            )
            return {"summary": "s", "comments": [], "coverage": "tools"}

        case = json.loads((CASES / "py-return-contract-caller.json").read_text())
        with tempfile.TemporaryDirectory() as folder, patch("garmrr.agent.review", review):
            report = run("--case", case["id"], "--mode", "tools", "--cassette-mode", "live",
                         "--out", f"{folder}/r.json")
        refs = {k: f"{case['id']}/{k}" for k in ("base", "head")}
        self.assertEqual(seen["pr"]["snapshot"], dict(refs, history=f"{case['id']}/history.json"))
        self.assertEqual(seen["head"], case["common"]["billing/invoice.py"])
        self.assertEqual(seen["base"], case["base"]["billing/rates.py"])
        self.assertEqual(seen["history"], case["history"])
        base, head = replay.trees(case)
        expected = sorted([f"{refs['base']}/{p}" for p in base] + [f"{refs['head']}/{p}" for p in head]
                          + [f"{case['id']}/history.json"])
        self.assertEqual(seen["listing"], expected)
        self.assertNotIn("defects", json.dumps(seen["pr"]))
        self.assertEqual([f["filename"] for f in seen["files"]], ["billing/rates.py", "tests/test_rates.py"])
        self.assertEqual(report["cases"][0]["coverage"], ["tools"])
        self.assertFalse(Path(seen["root"]).exists())
        self.assertNotIn("SNAPSHOT_ROOT", os.environ)

    def test_diff_mode_and_errors(self):
        calls = []

        async def review(model, pr, files, *_):
            calls.append(pr)
            if pr["title"].startswith("Turn job"):
                raise RuntimeError("model failed")
            return {"summary": "s", "comments": [
                {"path": files[0]["filename"], "line": 4, "side": "RIGHT", "severity": "medium", "body": "m"},
                {"path": files[0]["filename"], "line": 5, "side": "RIGHT", "severity": "high", "body": "h"},
            ]}

        with tempfile.TemporaryDirectory() as folder, patch("garmrr.agent.review", review):
            report = run("--case", "py-config-default-flip", "--case", "py-ack-before-commit",
                         "--cassette-mode", "live", "--out", f"{folder}/r.json")
            saved = json.loads(Path(folder, "r.json").read_text())
        self.assertTrue(all("snapshot" not in pr for pr in calls))
        ack, flip = report["cases"]
        self.assertEqual(calls[0]["rules"], ["Flag handlers that acknowledge a job before its database transaction commits."])
        self.assertEqual([f["line"] for f in ack["findings"]], [5, 4])
        self.assertEqual(ack["findings"][0], {"path": "payments/consumer.py", "line": 5, "side": "RIGHT", "body": "h"})
        self.assertEqual((flip["error"], flip["findings"]), ("RuntimeError: model failed", []))
        self.assertEqual(report["metrics"]["overall"]["errors"], 1)
        self.assertEqual(saved["metrics"], report["metrics"])

    def test_excluded_and_oversized(self):
        case = json.loads((CASES / "docs-only.json").read_text())
        case["common"][".garmrr.json"] = json.dumps({"exclude": ["docs/*"]})
        case["head"]["big.txt"] = "x\n" * 30000
        args = replay.parser().parse_args(["--cassette-mode", "live"])

        async def review(model, pr, files, *_):
            return {"summary": "s", "comments": [], "unread": ["big.txt"]}

        with patch("garmrr.agent.review", review):
            out = asyncio.run(replay.review_case(case, args, Path("/nonexistent")))
        self.assertEqual((out["files"], out["excluded"], out["skipped"]),
                         (["README.md", "big.txt"], ["docs/config.md"], ["big.txt"]))

    def test_a_defect_on_a_removed_line_is_matched(self):
        defect = {"id": "d", "path": "guard.py", "lines": [2], "side": "LEFT", "root_cause": "r"}
        case = dict(id="c", title="t", source="handmade", base={"guard.py": "a\nb\n"}, head={}, defects=[defect])
        replay.check(case)
        with self.assertRaises(ValueError):
            replay.check(dict(case, defects=[dict(defect, side="RIGHT")]))

        async def review(model, pr, files, *_):
            return {"summary": "s", "comments": [
                {"path": "guard.py", "line": 2, "side": "LEFT", "severity": "high", "body": "b"}]}

        with patch("garmrr.agent.review", review):
            out = asyncio.run(replay.review_case(case, replay.parser().parse_args(["--cassette-mode", "live"]), Path("/nonexistent")))
        self.assertEqual((out["error"], grade.grade(out)["found"]), (None, ["d"]))

    def test_pins(self):
        async def review(model, pr, files, *_):
            return {"summary": "s", "comments": []}

        with tempfile.TemporaryDirectory() as folder, patch("garmrr.agent.review", review):
            first = run("--split", "heldout", "--model", "m:x", "--cassette-mode", "live", "--out", f"{folder}/a.json")
            with patch.object(prompts, "REVIEW", prompts.REVIEW + " "):
                second = run("--split", "heldout", "--model", "m:x", "--cassette-mode", "live", "--out", f"{folder}/b.json")
        pins = first["pins"]
        digest = hashlib.sha256()
        for path in sorted(CASES.glob("*.json")):
            if json.loads(path.read_text()).get("split") == "heldout":
                digest.update(path.name.encode() + b"\0" + path.read_bytes())
        self.assertEqual(pins["suite"], digest.hexdigest())
        self.assertEqual((pins["model"], pins["mode"], pins["split"]), ("m:x", "diff", "heldout"))
        self.assertEqual(pins["cases"], [r["id"] for r in first["cases"]])
        self.assertTrue(all(r["split"] == "heldout" for r in first["cases"]))
        self.assertNotEqual(pins["prompt"], second["pins"]["prompt"])
        self.assertEqual(pins["limits"]["worker"]["patch_chars"], 800000)
        self.assertEqual(pins["prices"], {"input": 0.25, "output": 2.0})
        self.assertIn("commit", pins)
        with self.assertRaises(SystemExit):
            run("--cassette-mode", "replay")
        with self.assertRaises(SystemExit):
            run("--case", "missing", "--cassette-mode", "live")

    def test_record_then_replay(self):
        async def offline(*args):
            raise AssertionError("replay must not call the model")

        ids = ["--case", "py-return-contract-caller", "--case", "docs-only"]
        with tempfile.TemporaryDirectory() as folder:
            with played(scripted), patch("garmrr.agent.agent.monotonic", count(0, 3).__next__):
                recorded = run(*ids, "--cassettes", f"{folder}/c", "--cassette-mode", "record",
                               "--out", f"{folder}/a.json", "--price-in", "1", "--price-out", "10")
            self.assertTrue(list(Path(folder, "c").glob("*.json")))
            for path in Path(folder, "c").glob("*.json"):
                path.write_text(json.dumps({k: v for k, v in json.loads(path.read_text()).items() if k != "model"}))
            with played(offline):
                replayed = run(*ids, "--cassettes", f"{folder}/c", "--out", f"{folder}/b.json",
                               "--price-in", "1", "--price-out", "10")
                missing = run("--case", "ts-guarded-caller", "--cassettes", f"{folder}/c", "--out", f"{folder}/m.json")
        same = ("findings", "grade", "tokens", "cost", "tool_calls", "summary", "model_elapsed")
        for a, b in zip(recorded["cases"], replayed["cases"]):
            self.assertEqual({k: a[k] for k in same}, {k: b[k] for k in same})
            self.assertIsNone(b["error"])
        caller = replayed["cases"][1]
        self.assertEqual(caller["tokens"], {"input": 2000, "output": 400})
        self.assertEqual(caller["cost"], 0.006)
        self.assertEqual(caller["latency"], 3.0)
        self.assertEqual(caller["tool_calls"][0], {"name": "read_file", "arguments": {"path": "x"}, "stage": "review"})
        self.assertEqual(caller["grade"]["found"], ["tuple-return"])
        drop = lambda m: {k: v for k, v in m["overall"].items() if k != "median_latency"}
        self.assertEqual(drop(replayed["metrics"]), drop(recorded["metrics"]))
        self.assertEqual(replayed["pins"]["cassette_mode"], "replay")
        self.assertIn("FileNotFoundError", missing["cases"][0]["error"])


class Compare(unittest.TestCase):
    def test_compare(self):
        d = {"id": "d1", "path": "a.py", "lines": [10], "root_cause": "wrong slice"}
        before = [result("p1", [d], []), result("p2", [], [{"path": "b.py", "line": 3, "body": "**High** · Style nit"}])]
        after = [result("p1", [d], [{"path": "a.py", "line": 11, "body": "**High** · Off by one"}]), result("p2", [], [])]
        pins = {"suite": "s", "model": "m", "mode": "diff", "prompt": "p1", "commit": "c"}
        a = {"pins": pins, "cases": before, "metrics": grade.metrics(before)}
        b = {"pins": dict(pins, mode="tools"), "cases": after, "metrics": grade.metrics(after)}
        text = compare.compare(a, b)
        self.assertIn('mode: "diff" -> "tools"', text)
        self.assertIn("New catches in B (1)\n- p1 d1: wrong slice", text)
        self.assertIn("Missed by B, caught by A (0)", text)
        self.assertIn("- p2 b.py:3 unadjudicated: **High** · Style nit", text)
        self.assertRegex(text, r"p1\s+handmade\s+0/1 fp 0\s+1/1 fp 0")
        self.assertRegex(text, r"recall\s+0%\s+100%\s+\+100%")
        self.assertIn("Dataset handmade", text)
        self.assertNotIn("warning", text)
        text = compare.compare(a, dict(b, pins=dict(pins, suite="other")))
        self.assertIn("warning: the reports replay different cases", text)


class Importer(unittest.TestCase):
    def test_import(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder) / "repo"
            repo.mkdir()
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com")

            def commit(message, files):
                for name, text in files.items():
                    (repo / name).parent.mkdir(parents=True, exist_ok=True)
                    (repo / name).write_bytes(text if isinstance(text, bytes) else text.encode())
                subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True, env=env)
                subprocess.run(["git", "-C", str(repo), "commit", "-qm", message], check=True, env=env)
                return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], check=True, env=env,
                                      capture_output=True, text=True).stdout.strip()

            subprocess.run(["git", "init", "-q", str(repo)], check=True)
            commit("Add lib", {"lib.py": "def f():\n    return 1\n", "use.py": "from lib import f\n", "logo.png": b"\0PNG"})
            base = commit("Add docs", {"README.md": "# r\n"})
            head = commit("Change f", {"lib.py": "def f():\n    return 2\n", "new.py": "x = 1\n"})
            commit("Fix f later", {"lib.py": "def f():\n    return 1\n"})
            labels = {"id": "sym-1", "title": "Change f", "body": "b", "tags": ["x"], "fix": "return 1",
                      "comments": ["human review"],
                      "defects": [{"id": "d", "path": "lib.py", "lines": [2], "root_cause": "r", "fix_sha": "z"}]}
            Path(folder, "labels.json").write_text(json.dumps(labels))
            with contextlib.redirect_stdout(io.StringIO()):
                import_git.main(["--repo", str(repo), "--base", base, "--head", head, "--labels",
                                 f"{folder}/labels.json", "--source", "symphony", "--dataset-version", "v1",
                                 "--out", f"{folder}/cases"])
            case = json.loads(Path(folder, "cases", "sym-1.json").read_text())
            narrow = import_git.build(repo, base, head, labels, "symphony", context="changed", commits=0)
        self.assertEqual(case["base"], {"lib.py": "def f():\n    return 1\n"})
        self.assertEqual(case["head"], {"lib.py": "def f():\n    return 2\n", "new.py": "x = 1\n"})
        self.assertEqual(case["common"], {"README.md": "# r\n", "use.py": "from lib import f\n"})
        self.assertEqual(case["origin"], {"base": base, "head": head, "dataset": {"name": "symphony", "version": "v1"}})
        self.assertEqual([h["message"] for h in case["history"]], ["Add docs", "Add lib"])
        self.assertEqual(case["history"][0]["files"], ["README.md"])
        self.assertEqual(case["defects"], [{"id": "d", "path": "lib.py", "lines": [2], "root_cause": "r"}])
        self.assertFalse({"fix", "comments"} & set(case))
        self.assertEqual((narrow["common"], narrow["history"]), ({}, []))
        replay.check(case)


class LabelTests(unittest.TestCase):
    def test_every_label_can_become_a_case(self):
        rows = [json.loads(line) for line in (CASES.parent / "labels.jsonl").read_text().splitlines()]
        self.assertEqual(len({row["id"] for row in rows}), len(rows))
        for row in rows:
            with self.subTest(row["id"]):
                for sha in (row["base"], row["head"]):
                    self.assertRegex(sha, r"^[0-9a-f]{40}$")
                self.assertTrue(row["title"] and row["found_by"]["url"] and any(row["confirmed"].values()))
                files = {found["path"]: "" for found in row["defects"] + row.get("false_alarms", [])}
                self.assertTrue(files)
                replay.check(dict({k: row[k] for k in import_git.LABELS}, source="garmrr", base={}, head=files, defects=row["defects"]))


class SyncTests(unittest.TestCase):
    base, first, second = "a" * 40, "b" * 40, "c" * 40

    def setUp(self):
        self.private, self.permission, self.posted = False, "admin", []
        bot = {"user": {"login": "garmrr[bot]"}, "reactions": {"-1": 1}}
        root = "https://api.github.com/repos/me/shop"
        self.finding = dict(
            bot, id=5, created_at="2026-12-25T08:47:50Z", path="shop.py", original_start_line=2, original_line=5, side="RIGHT", body="**Wrong total**",
            original_commit_id=self.first, url=root + "/pulls/comments/5", html_url="https://x/5", pull_request_url=root + "/pulls/7")
        marked = f"<!-- garmrr:{self.second}:0 -->"
        overview = dict(bot, id=6, body=marked, url=root + "/issues/comments/6", html_url="https://x/6", issue_url=root + "/issues/7")
        helped = dict(bot, id=8, body="<!-- garmrr-help:1 -->", url=root + "/issues/comments/8", issue_url=root + "/issues/9")
        down = [{"content": "-1", "created_at": "2026-12-25T08:52:00Z", "user": {"login": "me"}}]
        self.github = {
            "/repos/me/shop/pulls/comments": [self.finding], "/repos/me/shop/issues/comments": [helped, overview],
            "/repos/me/shop/pulls/comments/5/reactions": down, "/repos/me/shop/issues/comments/6/reactions": down,
            "/repos/me/shop/pulls/7": {"title": "Totals", "body": None, "base": {"sha": "d" * 40}},
            **{f"/repos/me/shop/compare/{'d' * 40}...{sha}": {"merge_base_commit": {"sha": self.base}}
               for sha in (self.first, self.second)},
        }

    def answer(self, request):
        path = request.url.path
        if request.url.host == "langfuse":
            if request.method == "POST":
                self.posted.append((path, json.loads(request.content)))
                return httpx.Response(200, json={})
            if request.url.params["name"] == "garmrr.session":
                data = [{"startTime": "1", "metadata": {"attributes.model": "openai:m", "attributes.effort": "low"}}]
            else:
                data = [dict(traceId=trace, startTime=ended, endTime=ended, input=json.dumps({"sha": sha}),
                             output=json.dumps({"status": "published", "verdict": "safe", "published": 0}))
                        for trace, sha, ended in (("t2", self.second, "2026-12-25T08:55:33.814Z"),
                                                  ("t1", self.first, "2026-12-25T08:47:54.346Z"))]
            return httpx.Response(200, json={"data": data, "meta": {}})
        if path == "/graphql":
            edits = [{"editedAt": f"2026-12-25T{time}:00Z", "diff": text} for time, text in (("08:50", "The answer"), ("08:40", "As reviewed"))]
            return httpx.Response(200, json={"data": {"repository": {"pullRequest": {"userContentEdits": {"nodes": edits}}}}})
        if path == "/repos/me/shop":
            return httpx.Response(200, json={"private": self.private})
        if path.endswith("/permission"):
            return httpx.Response(200, json={"permission": self.permission})
        if "/contents/" in path:
            self.assertIn(request.url.params["ref"], (self.first, self.second))
            return httpx.Response(200, text="x\n" * 9) if path.endswith("/shop.py") else httpx.Response(404)
        return httpx.Response(200, json=self.github[path])

    def sync(self, *answers, labels=()):
        api, traces = (httpx.Client(base_url=url, transport=httpx.MockTransport(self.answer))
                       for url in ("https://api.github.com", "https://langfuse"))
        with api, traces, patch.dict(os.environ, BOT_LOGIN="garmrr[bot]"), contextlib.redirect_stdout(io.StringIO()), \
                patch("builtins.input", side_effect=answers):
            found = list(sync.collect(api, traces, "me/shop", list(labels)))
            sync.upload(traces, found)
        return found

    def test_a_confirmed_thumbs_down_becomes_a_label(self):
        alarm, miss = self.sync("y", "The caller checks it", "y", "gone.py", "shop.py", "10", "8-9", "Off by one", "test_total")
        for label in (alarm, miss):
            self.assertEqual((label["base"], label["head"], label["body"]), (self.base, self.first, "As reviewed"))
            self.assertEqual((label["review"]["trace"], label["review"]["model"]), ("t1", "openai:m"))
        self.assertEqual((alarm["defects"], alarm["false_alarms"][0]["lines"]), ([], [2, 3, 4, 5]))
        self.assertEqual((miss["defects"][0]["path"], miss["defects"][0]["lines"]), ("shop.py", [8, 9]))
        items = [body for path, body in self.posted if path.endswith("dataset-items")]
        self.assertEqual([i["id"] for i in items], ["shop-7-5", "shop-7-6-" + "b" * 7])
        self.assertEqual(items[1]["expectedOutput"], {"defects": miss["defects"], "false_alarms": []})
        self.assertNotIn("Off by one", json.dumps(items[1]["input"]))
        self.assertEqual(self.sync(labels=[alarm, miss]), [])

    def test_each_reaction_is_about_the_review_before_it(self):
        self.github["/repos/me/shop/issues/comments/6/reactions"] = [
            {"content": "-1", "created_at": f"2026-12-25T{time}:00Z", "user": {"login": "me"}} for time in ("08:52", "09:00", "09:01")]
        found = self.sync("n", *("y", "shop.py", "3", "Off by one", "test_total") * 2)
        self.assertEqual([(f["head"], f["review"]["trace"]) for f in found], [(self.first, "t1"), (self.second, "t2")])

    def test_a_thumbs_down_needs_a_yes_and_write_access(self):
        self.assertEqual(self.sync("", "n"), [])
        self.permission = "read"
        self.assertEqual(self.sync(), [])

    def test_a_private_repository_is_refused(self):
        self.private = True
        with self.assertRaises(SystemExit):
            self.sync()

    def test_a_repeated_false_alarm_counts_against_precision(self):
        wrong = [{"path": "shop.py", "lines": [2, 3]}]
        graded = grade.grade(result(findings=[{"path": "shop.py", "line": 3}, {"path": "shop.py", "line": 9}], false_alarms=wrong))
        self.assertEqual([f["verdict"] for f in graded["findings"]], ["incorrect", "unadjudicated"])


if __name__ == "__main__":
    unittest.main()
