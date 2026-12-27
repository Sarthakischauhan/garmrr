import asyncio
import contextlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evals.replay import write_tree
from garmrr.agent.codebase import NO_CONTEXT, local
from garmrr.agent.models.diff import changes, edits, patch_lines, shown_fix
from garmrr.agent.models.proof import Fix, Proof, verdict
from garmrr.agent.prompts import REVIEW, SETTLE
from garmrr.agent.session import review_files
from garmrr.agent.settings import SandboxLimits
from garmrr.agent.tools.bash import Bash
from garmrr.agent.tools.finish import Finish, room
from garmrr.agent.tools.read_diff import ReadDiff
from garmrr.agent.tools.report import Prover
from garmrr.sandbox import docker, fly
from garmrr.sandbox.shell import bounded
from garmrr.server.models import presentation
from tests.fixtures import played

BASE = {"cart.py": "def total(items):\n    if not items:\n        return 0\n    return sum(items) / len(items)\n",
        "report.py": "from cart import total\n\ndef mean():\n    return total([])\n"}
HEAD = {**BASE, "cart.py": "def total(items):\n    return sum(items) / len(items)  # simpler\n"}
FILES = [{"filename": "cart.py", "patch": "@@ -1,4 +1,2 @@\n def total(items):\n-    if not items:\n-        return 0\n"
                                          "-    return sum(items) / len(items)\n+    return sum(items) / len(items)  # simpler"}]
FINDING = dict(path="cart.py", line=2, side="base", severity="high", happens="ordinary", title="An empty cart crashes the report",
               explanation="mean() passes an empty list, so total() now divides by zero.", fix="Restore the empty check.",
               evidence=[dict(path="report.py", revision="head", line=4, code="return total([])")])
TEST = dict(command="python3 -c 'from cart import total; assert total([]) == 0'")


class AgentTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.checkout()
        self.enterContext(patch.dict(os.environ, SNAPSHOT_ROOT=str(self.root)))

    def checkout(self):
        for name, tree in (("head", HEAD), ("base", BASE)):
            write_tree(self.root / ("r/" + name), tree)

    async def shell(self, command, fresh=False):
        if fresh:
            self.checkout()
        done = await asyncio.to_thread(subprocess.run, bounded(command, 10), cwd=self.root / "r/head", capture_output=True)
        return done.stdout.decode()

    def machine(self, payload):
        machine = docker.Sandbox(SandboxLimits(), local(payload))
        machine.bash = self.shell
        return machine

    async def run_agent(self, script, shell=True, snapshot=True, pr=None, sandbox=None, found=None):
        async def live(model, system, data, tools, limits, **runtime):
            self.data, self.limits = data, limits
            self.system = system
            self.tools, self.names = tools, [t.name for t in tools]

            async def call(name, **args):
                return await next(t for t in tools if t.name == name).execute(sink=None, args=args)

            await script(call)
            return {"output_text": "Simplifies total.", "tool_calls": [], "usage": {}}

        payload = dict(title="Simplify", **(pr or {}))
        if snapshot:
            payload["snapshot"] = {"head": "r/head", "base": "r/base"}
        if snapshot and shell and not sandbox:
            sandbox = self.machine(payload)
        with played(live):
            return await review_files(payload, FILES, sandbox, model="m:x", found=found)

    async def test_each_accepted_finding_is_passed_on_at_once(self):
        seen = []

        async def found(finding):
            seen.append((finding["path"], finding["model"]))

        async def script(call):
            await call("report", **dict(FINDING, evidence="no such code"))
            self.assertEqual(seen, [])
            self.assertEqual(await call("report", **FINDING), "accepted")
            self.assertEqual(seen, [("cart.py", "m:x")])

        await self.run_agent(script, shell=False, found=found)

    async def test_suggestions_for_proven_bugs_must_fix_them(self):
        finding = dict(FINDING, side="head", test=TEST)
        fixed = "    return sum(items) / len(items) if items else 0"

        async def script(call):
            refused = await call("report", **finding, suggestion="    return sum(items) / len(items)")
            self.assertIn("still fails with your suggestion", refused)
            self.assertIn("ZeroDivisionError", refused)
            self.assertIn("still fails", await call("report", **finding, suggestion="return broken("))
            await call("bash", command="echo 'raise SystemExit(1)' > cart.py")
            self.assertEqual(await call("report", **finding, suggestion=fixed), "accepted")

        comment, = (await self.run_agent(script))["comments"]
        self.assertTrue(comment["tested"])
        self.assertTrue(comment["body"].index(f"```suggestion\n{fixed}\n```") < comment["body"].index("<details>"))
        self.assertEqual((self.root / "r/head/cart.py").read_text(), HEAD["cart.py"])

    async def test_fix_replaces_exactly_the_given_lines(self):
        (self.root / "r/head/run.sh").write_text("one\ntwo\nthree")
        (self.root / "r/head/run.sh").chmod(0o755)
        prover = Prover(self.shell)
        for first, last, content, expected in (
            (1, 1, "1", "1,two,three"), (2, 3, "2\n3", "one,2,3"), (2, 2, "", "one,three"), (1, 3, "it's $x", "it's $x"),
        ):
            proof = Proof("", "test -x run.sh && paste -sd, run.sh", None, None)
            self.assertEqual(await prover.fixes(proof, Fix("run.sh", first, last, content)), (True, f"{expected}\n\nexit=0"))
        self.assertEqual(await prover.fixes(Proof("", "true", "run.sh", "x"), Fix("run.sh", 1, 1, "")), (None, ""))
        works, _ = await prover.fixes(Proof("", "true", None, None), Fix("no/such.py", 1, 1, ""))
        self.assertIsNone(works)

    async def test_a_fix_test_that_never_finished_is_inconclusive(self):
        for code, expected in ((0, True), (1, False), (124, None), (137, None), (125, None)):
            async def shell(command, fresh=False):
                return f"exit={code}"
            works, _ = await Prover(shell).fixes(Proof("", "true", None, None), Fix("a.py", 1, 1, "x"))
            self.assertIs(works, expected, code)

    async def test_a_test_that_holds_the_output_open_is_inconclusive(self):
        async def shell(command, fresh=False):
            raise TimeoutError
        prover = Prover(shell)
        with self.assertRaisesRegex(ValueError, "inconclusive: timed out"):
            await prover.prove("sleep 99 &")
        self.assertEqual(await prover.fixes(Proof("", "sleep 99 &", None, None), Fix("a.py", 1, 1, "x")), (None, ""))

        async def expired(command, fresh=False):
            raise TimeoutError("Sprite expired")
        with self.assertRaisesRegex(TimeoutError, "Sprite expired"):
            await Prover(expired).prove("true")

    async def test_reports_on_a_file_that_was_only_renamed(self):
        moved = [{"filename": "cart.py", "patch": "renamed from basket.py, content unchanged"}]

        async def script(call):
            self.assertIn("no changed lines", await call("report", **dict(FINDING, line=1), suggestion="x"))
            self.assertEqual(await call("report", **dict(FINDING, line=1)), "accepted")
            self.assertIn("already reported", await call("report", **dict(FINDING, line=2)))

        with patch(__name__ + ".FILES", moved):
            found, = (await self.run_agent(script))["comments"]
        self.assertEqual((found["path"], found["line"]), ("cart.py", None))
        self.assertEqual(set(presentation.inline(found)), {"path", "subject_type", "body"})
        self.assertIn("| `cart.py` |", presentation.table([found]))

    async def test_closes_an_earlier_finding_only_with_a_reason_and_code_that_shows_it(self):
        line = "return sum(items) / len(items)  # simpler"
        shown = dict(path="cart.py", revision="head", line=2, code=line)
        found = dict(id="f1", path="cart.py", line=2, body="**Slow**", thread="T", comment=7, commit="old", code=" ".join(line.split()),
                     replies=[dict(role="team", body="Callers never pass an empty list")])

        def files(row, name="cart.py"):
            return [{"filename": name, "patch": f"@@ -2 +2 @@\n{row}"}]

        async def settle(since, *tries):
            said = []

            async def script(call):
                for args in tries:
                    said.append(await call("finish", review="x", checked=["x"], close=[
                        dict(dict(id="f1", outcome="fixed", reason="Because.", evidence=[shown]), **args)]))

            result = await self.run_agent(script, pr=dict(open_findings=[dict(found, since=since)]))
            return [s.partition(":")[0] for s in said], result["settled"]

        said, settled = await settle(
            files(f"+{line}"), dict(id="f9"), dict(evidence=[]), dict(evidence=[dict(shown, code="if not items:")]),
            dict(evidence=[dict(shown, revision="base", code="if not items:")]), dict(reason=" "), dict(outcome="wontfix"),
            dict(reason="@dev was right."), {})
        self.assertEqual(said, ["refused"] * 6 + ["accepted"] * 2)
        self.assertEqual(settled, [dict(id="f1", outcome="fixed", reason="`@dev` was right.", evidence=[shown])])
        self.assertEqual(self.data["open_findings"], [{k: found[k] for k in ("id", "path", "line", "body", "replies")}])
        self.assertTrue(self.system.endswith(SETTLE))
        said, settled = await settle([], {}, dict(outcome="not_a_bug"))
        self.assertEqual((said, settled[0]["outcome"]), (["refused", "accepted"], "not_a_bug"))
        write_tree(self.root / "r/head", {"tests/test_cart.py": "assert total([1]) == 1\n"})
        test = dict(path="tests/test_cart.py", revision="head", line=1, code="assert total([1]) == 1")
        self.assertEqual((await settle(files("+" + test["code"], test["path"]), dict(evidence=[test])))[0], ["refused"])
        found["proven"] = True
        self.assertEqual((await settle([], dict(outcome="not_a_bug")))[0], ["refused"])
        for unclear in (files(f"-{line}"), None):
            self.assertEqual((await settle(unclear, {}))[0], ["accepted"])

    async def test_finish_keeps_what_is_right_and_names_what_is_not(self):
        async def script(call):
            self.schema = next(t for t in self.tools if t.name == "finish").get_schema()["parameters"]["properties"]
            refused = await call("finish", review="Adds a cart.", checked=["Empty cart: fine"], labels=["docs"], close=[dict(id="f9")])
            for part in ("labels: docs not in available_labels", "f9: not in open_findings", "Everything else is saved"):
                self.assertIn(part, refused)
            self.assertEqual(await call("finish", labels=["BUG"]), "accepted")

        result = await self.run_agent(script, pr=dict(available_labels=[dict(name="bug")]))
        self.assertEqual((result["review"], result["labels"]), ("Adds a cart.\n\n**Checked**\n\n- Empty cart: fine", ["bug"]))
        self.assertEqual(set(self.schema), {"review", "checked", "labels", "withdraw"})

    def test_moved_and_indented_lines_are_not_edits(self):
        patch = "@@ -1,3 +1,3 @@\n-    base = old()\n-gone()\n same()\n+# Why\n+        base = old()"
        self.assertEqual(edits([{"filename": "a.py", "patch": patch}, {"filename": "b.py"}]), ({"# Why"}, {"gone()"}))
        files = [{"filename": "a.py", "patch": "@@ -1 +0,0 @@\n-send()"}, {"filename": "b.py", "patch": "@@ -0,0 +1 @@\n+send()"}]
        self.assertEqual(edits(files), ({"send()"}, {"send()"}))

    def test_the_change_that_fixed_a_finding_is_found(self):
        patch = "@@ -1,4 +1,5 @@\n def total(items):\n-    return sum(items) / len(items)\n+    if not items:\n+        return 0\n x\n+y"
        files = [{"filename": "b.py", "patch": "@@ -0,0 +1 @@\n+if not items:"}, {"filename": "cart.py", "patch": patch}]
        finding = dict(path="cart.py", code="return sum(items) / len(items)")
        rows = ["-    return sum(items) / len(items)", "+    if not items:", "+        return 0"]
        self.assertEqual(shown_fix(files, finding, [dict(path="cart.py", code="  return 0")]), dict(path="cart.py", line=3, rows=rows))
        self.assertEqual(shown_fix(files, finding, [dict(path="cart.py", code="x")]), dict(path="cart.py", line=2, rows=rows))
        self.assertIsNone(shown_fix(files, dict(finding, code=""), [dict(path="cart.py", code="x")]))
        long = [{"filename": "a.py", "patch": "@@ -0,0 +1,40 @@\n" + "\n".join(f"+{n}" for n in range(40))}]
        fix = shown_fix(long, dict(path="a.py", code=""), [dict(path="a.py", code="39")])
        self.assertEqual((fix["line"], len(fix["rows"]), fix["rows"][-1]), (40, 12, "+39"))

    async def test_writes_the_review_in_a_form_of_its_own(self):
        text = "An empty cart now fails:\n\n```python\ntotal([])  # ZeroDivisionError\n```"

        async def script(call):
            for bad, why in (({}, "write 1 to"), (dict(review="x" * 801), "write 1 to"), (dict(review="```\nx"), "close the code"),
                             (dict(review="<details>x"), "leave out <details>")):
                self.assertIn(why, await call("finish", **bad))
            self.assertEqual(await call("finish", review="First try", checked=["Old"]), "accepted")
            self.assertEqual(await call("finish", review=text + "\n\nAsk @ops",
                                        checked=["Empty cart in `cart.py`:\n still 0", "Totals: ask @ops"]), "accepted")

        self.assertEqual((await self.run_agent(script))["review"],
                         f"{text}\n\nAsk `@ops`\n\n**Checked**\n\n- Empty cart in `cart.py`: still 0\n- Totals: ask `@ops`")

    def test_a_review_says_what_was_checked(self):
        ending = Finish(None)
        for bad in (None, [], ["a"] * 5, "a", [1], [""], ["x" * 161]):
            self.assertIn("checked: ", asyncio.run(ending.finish(review="Adds x.", checked=bad)), bad)
        self.assertEqual(ending.review, "Adds x.")
        asyncio.run(ending.finish(checked=["Empty input: fine"]))
        self.assertEqual(ending.review, "Adds x.\n\n**Checked**\n\n- Empty input: fine")

    def test_the_skill_reaches_the_agent_without_its_header(self):
        self.assertIn("You decide what this review looks like", REVIEW)
        self.assertNotIn("name: write-review", REVIEW)
        self.assertIn("nobody has settled", SETTLE)

    async def test_proves_and_reports_a_removed_check(self):
        async def script(call):
            self.assertIn("report.py", await call("bash", command="grep -rn 'total(' ."))
            await call("bash", command="echo 'def total(items): return 0' > cart.py")
            refused = await call("report", **FINDING, test=dict(command="python3 -c 'import cart'"))
            self.assertIn("refused: not reproduced", refused)
            self.assertEqual(await call("report", **FINDING, test=dict(TEST, path="", content="")), "accepted")

        result = await self.run_agent(script)
        comment, = result["comments"]
        self.assertEqual((comment["path"], comment["line"], comment["side"], comment["proven"]), ("cart.py", 2, "LEFT", True))
        self.assertTrue(comment["body"].startswith("**An empty cart crashes the report**\n\nmean() passes an empty list"))
        self.assertIn("passes on the base branch and fails on this pull request.\n\n```\npython3 -c", comment["body"])
        self.assertEqual(result["summary"], "Simplifies total.")
        self.assertEqual(result["coverage"]["proofs"], 1)
        self.assertEqual(self.names, ["bash", "codemode", "read_diff", "report", "finish"])
        self.assertFalse((self.root / "r/head/test.py").exists())

    async def test_refusals_explain_themselves_and_can_be_corrected(self):
        async def script(call):
            for change, reason in (
                (dict(test=TEST), "no sandbox"),
                (dict(line=9), "cart.py:9 is not a changed line. Changed lines here with side head: 2; with side base: 2"),
                (dict(path="report.py"), "report.py:2 is not a changed line. This file did not change. Changed files: cart.py"),
                (dict(side="head", line=1), "cart.py:1 is not a changed line"),
                (dict(evidence=[]), "cite at least one line"),
                (dict(evidence=[dict(FINDING["evidence"][0], code="return total(None)")]), "It reads: return total([])"),
                (dict(evidence=[dict(FINDING["evidence"][0], path="gone.py")]), "does not contain that code"),
                (dict(title=""), "title must be"),
                (dict(happens="often"), "happens must be"),
                (dict(happens="rare"), "a rare bug is medium"),
                (dict(suggestion="x"), "suggestion may only replace"),
                (dict(start_line=1), "start_line must be"),
            ):
                self.assertIn(reason, await call("report", **{**FINDING, **change}))
            self.assertIn("refused: malformed", await call("report", path="cart.py", evidence=FINDING["evidence"]))
            self.assertEqual(await call(
                "report", **FINDING, start_line=FINDING["line"], test={}, suggestion=""), "accepted")
            self.assertEqual(await call("report", **dict(FINDING, line=3)), "refused: already reported")

        result = await self.run_agent(script, shell=False)
        self.assertEqual(len(result["comments"]), 1)
        self.assertFalse(result["comments"][0]["proven"])
        self.assertNotIn("suggestion", result["comments"][0]["body"])
        self.assertEqual(len(result["rejected"]), 14)
        self.assertNotIn("bash", self.names)

    async def test_real_symphony_loop_drives_the_tools(self):
        from core_ai import ModelRegistry
        from core_ai.types import StreamEvent

        seen, hang = [], None
        script = [
            ("bash", dict(command="diff -u ../base/cart.py cart.py")),
            ("report", dict(FINDING, line=9, test=TEST)),
            ("report", dict(FINDING, test=TEST)),
        ]

        class Provider:
            async def stream(self, model, messages, tools=None, **options):
                step = len(seen)
                if step == hang:
                    await asyncio.sleep(30)
                seen.append(json.dumps([m.model_dump(mode="json") for m in messages]))
                if step < len(script):
                    name, args = script[step]
                    yield StreamEvent(type="toolcall_start", tool_call_id=f"c{step}", tool_name=name)
                    yield StreamEvent(type="toolcall_delta", tool_call_id=f"c{step}", delta=json.dumps(args))
                else:
                    yield StreamEvent(type="text_delta", delta="Simplifies total.")
                yield StreamEvent(type="done")

            async def aclose(self):
                pass

        registry = ModelRegistry()
        registry.register("fake", Provider())
        payload = dict(title="Simplify", snapshot={"head": "r/head", "base": "r/base"})
        with patch("core_ai.build_default_registry", return_value=registry), \
                patch.dict(os.environ, SESSION_DIR=str(self.root / "s")):
            result = await review_files(payload, FILES, self.machine(payload), model="fake:x")
        self.assertEqual(len(seen), 4)
        self.assertIn("simpler", seen[1])
        self.assertIn("refused: cart.py:9 is not a changed line", seen[2])
        self.assertEqual([c["line"] for c in result["comments"]], [2])
        self.assertIsNone(result["stopped"])
        self.assertEqual((result["summary"], result["coverage"]["tool_calls"]), ("Simplifies total.", 3))
        seen.clear()
        hang = 3
        with patch("core_ai.build_default_registry", return_value=registry):
            result = await review_files(payload, FILES, self.machine(payload), seconds=4, model="fake:x")
        self.assertEqual([c["line"] for c in result["comments"]], [2])
        self.assertEqual((result["stopped"], result["summary"]),
                         ("max_runtime_seconds", "Stopped at max_runtime_seconds before finishing."))

    async def test_moved_findings_are_not_repeated(self):
        prior = [dict(path="cart.py", line=80, body="**An empty cart crashes the report**\n\nOlder wording")]

        async def script(call):
            self.assertEqual(await call("report", **FINDING), "refused: already reported")

        self.assertEqual((await self.run_agent(script, pr=dict(prior=prior)))["comments"], [])
        self.assertEqual(self.data["already_reported"], prior)

    async def test_severity_floor_and_order(self):
        async def script(call):
            for n, severity in enumerate(("medium", "high")):
                last = await call("report", **dict(FINDING, title=severity, severity=severity))
            return last

        both = await self.run_agent(script)
        self.assertEqual([c["severity"] for c in both["comments"]], ["high", "medium"])
        strict = await self.run_agent(script, pr=dict(min_severity="high"))
        self.assertEqual([c["severity"] for c in strict["comments"]], ["high"])

    async def test_a_rare_bug_is_high_only_when_reproduced(self):
        async def script(call):
            self.assertIn("medium unless", await call("report", **dict(FINDING, happens="rare")))
            self.assertEqual(await call("report", **dict(FINDING, happens="rare", test=TEST)), "accepted")
            self.assertEqual(await call("report", **dict(FINDING, happens="rare", severity="medium", title="Slow")), "accepted")

        self.assertEqual([c["severity"] for c in (await self.run_agent(script))["comments"]], ["high", "medium"])

    async def test_diff_only_evidence_must_be_in_the_diff(self):
        async def script(call):
            self.assertEqual(self.names, ["codemode", "read_diff", "report", "finish"])
            self.assertIn("does not contain", await call("report", **FINDING))
            seen = [dict(path="cart.py", revision="base", line=2, code="if not items:")]
            self.assertEqual(await call("report", **dict(FINDING, evidence=seen)), "accepted")

        result = await self.run_agent(script, snapshot=False)
        self.assertEqual(result["coverage"]["mode"], "diff")
        self.assertNotIn("warning", result["coverage"])

    async def test_unavailable_sandbox_falls_back_to_the_diff(self):
        async def script(call):
            self.assertEqual(self.names, ["codemode", "read_diff", "report", "finish"])

        with patch.object(fly, "create_sprite", side_effect=RuntimeError("no sprite")):
            async with fly.Sandbox(SandboxLimits(), "o/r", "a" * 40, "b" * 40) as box:
                result = await self.run_agent(script, snapshot=False, sandbox=box)
        self.assertEqual(result["coverage"]["warning"], NO_CONTEXT)

    async def test_call_budget_never_blocks_reporting(self):
        async def script(call):
            args = dict(command="cat cart.py") if "bash" in self.names else dict(path="cart.py")
            self.assertIn("simpler", await call(self.names[0], **args))
            self.assertIn("budget", await call(self.names[0], **args))
            self.assertEqual(await call("report", **FINDING), "accepted")

        config = self.root / "runs.yaml"
        config.write_text("stages: {review: {max_tool_calls: 1}}")
        with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(config)):
            for shell in (True, False):
                self.assertEqual(len((await self.run_agent(script, shell=shell))["comments"]), 1)
        self.assertNotIn("max_tool_calls", self.limits)

    async def test_a_shell_replaces_the_file_tools(self):
        async def script(call):
            self.assertIn("return total([])", await call("bash", command="grep -rn 'total(' --include=*.py ."))
            self.assertIn("error", await call("bash", command=" "))

        result = await self.run_agent(script)
        self.assertEqual((self.names[0], result["coverage"]["mode"]), ("bash", "shell"))
        self.assertNotIn("nobody has settled", self.system)
        with patch.object(self, "shell", side_effect=TimeoutError):
            self.assertIn("no answer in 9 seconds", await Bash(self.shell, 9).bash("sleep 99 &"))
        self.assertNotIn("read_file", self.names)
        result = await self.run_agent(lambda call: call("read_file", path="cart.py"), shell=False)
        self.assertNotIn("bash", self.names)
        self.assertEqual(result["coverage"]["mode"], "tools")

    async def test_the_agent_opens_what_did_not_fit_and_the_rest_is_reported(self):
        wide = "@@ -0,0 +1,2000 @@\n" + "\n".join(f"+value_{n} = {n}" for n in range(2000))
        many = [*FILES, *({"filename": name, "patch": wide} for name in ("big.py", "other.py"))]

        async def script(call):
            self.assertEqual([path for path, _ in self.data["patches"]], ["cart.py"])
            self.assertEqual(self.data["more_files"], [dict(path=n, rows=2001) for n in ("big.py", "other.py")])
            for bad in (dict(path="gone.py"), dict(path="big.py", start=9000)):
                self.assertIn("error", await call("read_diff", **bad))
            await call("read_diff", path="other.py")
            start = 1
            while start:
                shown = await call("read_diff", path="big.py", start=start)
                self.assertLess(len(shown), 32000)
                _, _, start = shown.partition("Continue with start=")
                start = int(start.rstrip("]") or 0)
            self.assertIn("2000 +value_1999 = 1999", shown)
            evidence = [dict(path="cart.py", revision="head", line=1, code="def total")]
            self.assertEqual(await call("report", **dict(FINDING, path="big.py", line=2000, side="head", evidence=evidence)), "accepted")

        config = self.root / "runs.yaml"
        config.write_text("worker: {patch_chars: 500}")
        with patch.dict(os.environ, GARMRR_RUN_CONFIG=str(config)), patch(__name__ + ".FILES", many):
            result = await self.run_agent(script)
        self.assertEqual(result["unread"], ["other.py"])

    async def test_every_part_of_a_long_line_can_be_read(self):
        code = "".join(f"f{n}();" for n in range(9000))
        for limit in (None, 32000, 1000):
            diff = ReadDiff([{"filename": "min.js", "patch": f"@@ -0,0 +1 @@\n+{code}"}], [{"filename": "min.js"}], limit)
            start, seen = 1, ""
            while start:
                self.assertEqual(diff.unread, ["min.js"])
                shown = await diff.read_diff("min.js", start)
                self.assertLess(len(shown), limit or 32000)
                shown, _, start = shown.partition("Continue with start=")
                start = int(start.rstrip("]") or 0)
                seen += "".join(part.lstrip("…") for part in shown.split("\n") if not part.startswith(("@@", "[")))
            self.assertEqual((seen, diff.unread), (f"1 +{code}", []))

    async def test_a_blank_test_is_no_test(self):
        async def script(call):
            self.assertEqual(await call("report", **FINDING, test=dict(command="", path="", content="")), "accepted")

        self.assertEqual(len((await self.run_agent(script))["comments"]), 1)

    async def test_a_refused_finding_is_corrected_or_withdrawn(self):
        done, other = dict(review="Simplifies total.", checked=["Empty cart: crashes"]), dict(FINDING, title="Totals are rounded")

        async def script(call):
            self.assertIn("open as r1", await call("report", **dict(FINDING, line=9)))
            self.assertIn("open as r1", await call("report", **dict(FINDING, line=8)))
            self.assertIn("open as r2", await call("report", **dict(other, line=9)))
            self.assertEqual(await call("report", **FINDING), "accepted")
            refused = await call("finish", **done, withdraw=[dict(id="r2", reason=" ")])
            self.assertIn("withdraw r2: reason", refused)
            refused = await call("finish", **done)
            self.assertIn("r2 (cart.py: Totals are rounded)", refused)
            self.assertNotIn("r1", refused)
            for _ in range(2):
                self.assertEqual(await call("finish", withdraw=[dict(id="r2", reason="round() is never called")]), "accepted")

        result = await self.run_agent(script)
        self.assertEqual((result["unsettled"], result["finished"]), ([], True))
        self.assertEqual([r.get("withdrawn") for r in result["rejected"]], [None, None, "round() is never called"])

    async def test_a_retry_that_nobody_needs_closes_the_refusal(self):
        for pr, retry, reason in (
            (dict(min_severity="high"), dict(severity="medium"), "only wants high"),
            (dict(prior=[dict(path="cart.py", line=2, body=f"**{FINDING['title']}**")]), {}, "already reported"),
        ):
            async def script(call):
                self.assertIn("open as r1", await call("report", **dict(FINDING, line=9)))
                self.assertIn(reason, await call("report", **dict(FINDING, **retry)))

            self.assertEqual((await self.run_agent(script, pr=pr))["unsettled"], [])

    async def test_a_finding_left_open_is_handed_over(self):
        async def script(call):
            await call("report", **dict(FINDING, line=9))
            await call("finish", review="Simplifies total.")

        result = await self.run_agent(script)
        self.assertEqual([(f["path"], f["title"]) for f in result["unsettled"]], [("cart.py", FINDING["title"])])
        self.assertFalse(result["finished"])

    async def test_a_test_that_shows_nothing_is_rejected(self):
        prover = Prover(self.shell)
        for command, reason in (
            ("true", "not reproduced"), ("false", "fails on both versions"), ("no-such-command", "command not found"),
        ):
            with self.assertRaisesRegex(ValueError, reason):
                await prover.prove(command)
        for options in (dict(path="../x", content=""), dict(path="x")):
            with self.assertRaises(ValueError):
                await prover.prove("true", **options)
        self.assertEqual(prover.proofs, {})
        proof = await prover.prove("python3 checks/t.py", "checks/t.py", "import sys; sys.path[:0] = ['.']\nfrom cart import total\ntotal([])\n")
        self.assertIn("from cart import total", proof.text)
        with patch.object(prover, "shell", side_effect=AssertionError):
            self.assertIs(await prover.prove(proof.command, proof.path, proof.content), proof)
        self.assertFalse((self.root / "r/head/checks").exists())

    async def test_a_proof_stops_once_it_cannot_succeed(self):
        for codes, runs in (({"head": 2, "base": 2}, 2), ({"head": 0, "base": 0}, 2), ({"head": 1, "base": 0}, 4)):
            seen = []

            async def shell(command, fresh=False):
                seen.append("base" if "../base" in command else "head")
                return f"exit={codes[seen[-1]]}"

            with contextlib.suppress(ValueError):
                await Prover(shell).prove("pytest")
            self.assertEqual(len(seen), runs, codes)

    def test_the_text_grows_with_the_change(self):
        self.assertEqual([room(rows) for rows in (1, 50, 5000)], [204, 400, 800])
        ending = Finish(None, limit=room(1))
        self.assertIn("write 1 to 204", asyncio.run(ending.finish(review="x" * 205)))

    def test_verdicts(self):
        self.assertTrue(verdict([1, 1], [0, 0])[0])
        for head, base in (([1, 0], [0, 0]), ([1, 1], [0, 1]), ([124, 124], [0, 0]), ([None, None], [0, 0]),
                           ([1, 1], [1, 1]), ([0, 0], [1, 1]), ([125, 125], [0, 0])):
            self.assertFalse(verdict(head, base)[0], (head, base))

    def test_patches_number_both_sides(self):
        patches, _ = changes(FILES)
        lines = patch_lines(patches)
        self.assertEqual(lines["cart.py", "base", 3], "        return 0")
        self.assertEqual(lines["cart.py", "head", 2], HEAD["cart.py"].splitlines()[1])
        self.assertIn("rejected_feedback", json.dumps(__import__("garmrr.agent.prompts", fromlist=["x"]).REVIEW))


if __name__ == "__main__":
    unittest.main()
