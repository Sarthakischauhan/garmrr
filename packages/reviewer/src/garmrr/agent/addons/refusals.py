"""End a session that keeps making calls garmrr refuses. Accepted findings are kept."""

from core_harness import Addon, HarnessLimitExceeded


class Refusals(Addon):
    name = "refusals"
    MAX = 8

    def __init__(self):
        self.count = 0

    async def on_tool(self, *, tool_call, result):
        refused = str(result.content).startswith("refused:")
        self.count = self.count + 1 if refused else 0
        if self.count >= self.MAX:
            raise HarnessLimitExceeded("refused_calls", self.count, self.MAX, "Too many refused calls in a row")
