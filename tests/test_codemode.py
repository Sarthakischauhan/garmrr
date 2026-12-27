import asyncio
import unittest
from types import SimpleNamespace

from garmrr.agent.tools import codemode


class CodemodeTests(unittest.IsolatedAsyncioTestCase):
    async def run_script(self, code, dispatch=None):
        self.calls, self.running, self.most = [], 0, 0

        async def answer(calls):
            self.calls += [(call.name, call.arguments) for call in calls]
            self.running += 1
            self.most = max(self.most, self.running)
            await asyncio.sleep(0.01)
            self.running -= 1
            return [SimpleNamespace(status="error" if call.arguments.get("fail") else "success", content=f"did {call.name}") for call in calls]

        token = codemode.current_nested_runner.set(answer)
        try:
            return await codemode.Codemode(2).codemode(code)
        finally:
            codemode.current_nested_runner.reset(token)

    async def test_only_what_comes_out_is_returned(self):
        for code, out in (("print(1)\n2", "1\n2"), ("'text'", "text"), ("{'a': (1, None)}", '{"a": [1, null]}'), ("x = 1", "The script printed nothing"),
                          ("await bash(command='ls')", "did bash"), ("await bash(fail=True)", "error: did bash"),
                          ("await bash('ls')", "error: bash takes only named arguments")):
            with self.subTest(code):
                self.assertEqual(await self.run_script(code), out)

    async def test_calls_run_side_by_side_within_the_limits(self):
        out = await self.run_script("import asyncio\nlen(set(await asyncio.gather(*[bash(command=str(n)) for n in range(70)])))")
        self.assertEqual((out, len(self.calls), self.most), ("2", codemode.CALLS, 2))

    async def test_mistakes_keep_what_was_printed(self):
        self.assertEqual(await self.run_script("print('seen')\n1/0"), "seen\nerror: ZeroDivisionError: division by zero")
        self.assertRegex(await self.run_script("print('seen')\n{(1, 2): 3}"), "^seen\nerror: ")
        self.assertRegex(await self.run_script("f("), "^error: ")
        for empty in (None, 3, " "):
            self.assertEqual(await self.run_script(empty), "error: code must not be empty")

    async def test_a_script_cannot_reach_the_machine_or_report(self):
        for code in ("open('/etc/passwd').read()", "import os\nos.environ['PATH']", "import subprocess", "import socket", "x = [0] * 10**9",
                     "print('x' * 200_000)", "await report(path='a')", "await finish(review='x')", "await codemode(code='1')"):
            with self.subTest(code):
                self.assertRegex(await self.run_script(code), r"(?s)^x*error: \w+")
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
