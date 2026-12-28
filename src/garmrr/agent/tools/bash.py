"""A shell in the sandbox that holds the code. How to explore is up to the agent."""

from core_harness import Tool

SPENT = "error: budget exhausted. Finish with the evidence you have."


class Bash:
    def __init__(self, shell, seconds, max_calls=None, max_bytes=None, hosts=()):
        self.shell, self.seconds, self.calls, self.bytes, self.hosts = shell, seconds, max_calls, max_bytes, hosts

    async def bash(self, command=None):
        if not isinstance(command, str) or not command.strip():
            return "error: command must not be empty"
        if 0 in (self.calls, self.bytes):
            return SPENT
        if self.calls is not None:
            self.calls -= 1
        try:
            output = await self.shell(command)
        except TimeoutError as error:
            if str(error):
                raise
            return f"error: no answer in {self.seconds} seconds. Send the output of a background process to a file"
        if self.bytes is not None:
            output = output.encode()[:self.bytes].decode(errors="ignore")
            self.bytes -= len(output.encode())
        return output

    def tool(self):
        network = (f"It can download from {', '.join(self.hosts)} and nowhere else, so install what a test needs"
                   if self.hosts else "There is no network, so nothing can be installed")
        return Tool(self.bash, name="bash", description=(
            "Run a command in the checkout of the pull request. The base branch is in ../base, so "
            "`diff -u ../base/src/app.py src/app.py` compares a file. ../history.json has recent commits to the changed files. "
            "Read, search, run tests, change code to try an idea: it is a private copy. "
            f"{network}. Each command starts "
            f"in the checkout again and stops after {self.seconds} seconds. Long output loses its middle, so read the "
            "lines you need, for example with `grep -n` and `sed -n 40,90p`."
        ), parameters={"type": "object", "required": ["command"], "properties": {
            "command": {"type": "string", "description": "A bash command or script"}}})
