import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from evals import replay
from garmrr.agent.session import review_files
from tests.fixtures import played

CASE = ["--case", "py-return-contract-caller"]


async def investigator(model, system, data, tools, limits, **runtime):
    calls = []

    async def use(name, **args):
        calls.append({"name": name, "arguments": args})
        return await next(t for t in tools if t.name == name).execute(sink=None, args=args)

    names = {t.name for t in tools}
    if names & {"search_code", "bash"}:
        row = "billing/invoice.py@head:6:     tax = amount * find_rate(country)"
        if "search_code" in names:
            assert row in await use("search_code", pattern="find_rate(")
        else:
            await use("bash", command="grep -rn 'find_rate(' .")
        finding = dict(path="billing/rates.py", line=11, severity="high", happens="ordinary", title="Every invoice now fails with a TypeError", explanation="invoice_total multiplies the result of find_rate, which is now a tuple.", fix="Return the rate alone and add a separate currency lookup.", evidence=[{"path": "billing/invoice.py", "revision": "head", "line": int(row.split(":")[1]),
                          "code": row.split(": ", 1)[1]}])
        if "bash" in names:
            refused = await use("report", **finding, test={"command": "python -m unittest discover -s tests"})
            assert refused.startswith("refused: inconclusive"), refused
        assert await use("report", **finding) == "accepted"
    usage = {"prompt_tokens": 1000, "completion_tokens": 200, "reasoning_tokens": 0, "total_tokens": 1200}
    return {"output_text": "find_rate returns a tuple.", "tool_calls": calls, "usage": usage}


class EndToEnd(unittest.TestCase):
    def run_mode(self, mode, folder):
        with played(investigator):
            return replay.main([*CASE, "--mode", mode, "--cassettes", f"{folder}/{mode}",
                                "--cassette-mode", "record", "--out", f"{folder}/{mode}.json"])

    def test_tools_find_cross_file_regression(self):
        with tempfile.TemporaryDirectory() as folder:
            diff = self.run_mode("diff", folder)
            tools = self.run_mode("tools", folder)
        self.assertEqual(diff["cases"][0]["grade"]["found"], [])
        case = tools["cases"][0]
        self.assertIsNone(case["error"])
        self.assertEqual(case["grade"]["found"], ["tuple-return"])
        self.assertIn("search_code", [c["name"] for c in case["tool_calls"]])
        self.assertEqual([c["mode"] for c in case["coverage"]], ["tools"])


class ProofInDocker(unittest.IsolatedAsyncioTestCase):
    async def test_in_process_agent_runs_proofs_in_a_sandbox(self):
        case = json.loads(Path("evals/cases/py-return-contract-caller.json").read_text())

        with tempfile.TemporaryDirectory() as tmp, patch.dict(
            os.environ, {"EXECUTION_BACKEND": "docker", "SNAPSHOT_ROOT": tmp}
        ), played(investigator), patch(
            "garmrr.sandbox.docker.docker", new_callable=AsyncMock, return_value="test result"
        ) as docker:
            payload = dict(case, snapshot=replay.snapshot(case, Path(tmp)), rules=[], guidance={},
                           min_severity="medium")
            async with replay.machine(payload) as sandbox:
                result = await review_files(payload, replay.changed_files(*replay.trees(case)), sandbox)
            self.assertEqual(result["session"]["model"], "openai:gpt-5.4-mini")
            self.assertEqual(len(result["comments"]), 1)
            commands = [call.args for call in docker.await_args_list]
            self.assertEqual([c[0] for c in commands], ["run", "exec", "exec", "rm", "run", "exec", *["exec"] * 2, "rm"])
            self.assertTrue(any("unittest discover" in part for part in commands[6]))
