"""A Python script that calls the other tools, so that the agent can plan work in code and read only what comes out.

The script itself has no files, network or packages. It reaches the code only through the tools, so every command in it still
runs in the sandbox.
"""

import asyncio
import json
from uuid import uuid4

import pydantic_monty as monty
from core_harness import Tool
from core_harness.tool_runner import current_nested_runner
from core_harness.types import ToolCall

CALLED = ("bash", "read_file", "search_code", "git_history", "read_diff", "spawn_agent", "message_agent", "skill", "mcp")
CALLS = 64
OUTPUT = 128_000
LIMITS = monty.ResourceLimits(max_feed_duration_secs=10, max_memory=64 * 1024 * 1024)


class Codemode:
    def __init__(self, parallel):
        self.parallel = parallel

    async def codemode(self, code=None):
        if not isinstance(code, str) or not code.strip():
            return "error: code must not be empty"
        dispatch, slots, left = current_nested_runner.get(), asyncio.Semaphore(self.parallel), CALLS

        def named(name):
            async def call(*args, **arguments):
                nonlocal left
                if args:
                    return f"error: {name} takes only named arguments"
                if left == 0:
                    return f"error: a script may make {CALLS} calls"
                left -= 1
                async with slots:
                    [result] = await dispatch([ToolCall(id=f"script-{uuid4().hex}", name=name, arguments=arguments)])
                return result.content if result.status == "success" else f"error: {result.content}"
            return call

        printed = monty.CollectString(OUTPUT)
        try:
            async with monty.AsyncMonty(max_processes=1) as pool, pool.checkout(limits=LIMITS) as session:
                value = await session.feed_run(code, external_lookup={name: named(name) for name in CALLED},
                                               print_callback=printed)
            last = value if value is None or isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
        except (monty.MontyError, TypeError) as error:
            return f"{printed.output}error: {error}"
        return printed.output + (last or "") or "The script printed nothing"

    def tool(self):
        return Tool(self.codemode, name="codemode", description=(
            "Run a Python script that calls your other tools, for work that is a loop, a filter or a fan-out: the same check "
            "over many files, or several helpers whose answers decide what comes next. Only what it prints, or its last "
            "expression, comes back. For one or two calls, call the tool itself. Every tool is an async function with the same "
            "named arguments and returns text, which starts with `error:` if it failed. `asyncio.gather` runs calls "
            "side by side:\n"
            "import asyncio\n"
            "found = await asyncio.gather(*[spawn_agent(prompt=f'Who calls {name}?', background=False) for name in names])\n"
            f"print([text for text in found if 'src/' in text])\nUp to {CALLS} calls. No files, network or packages of its own: "
            "use `bash` to work with files. What `bash` returns ends with a line such as `exit=0`. "
            "`report` and `finish` are not available, so read what a script found before you report it."
        ), parameters={"type": "object", "required": ["code"], "properties": {
            "code": {"type": "string", "description": "Python with top-level await"}}})
