"""Whether a test shows a bug: it passes on base and fails on the pull request. garmrr decides, not the model."""

import base64
import re
import shlex
from dataclasses import dataclass

from garmrr.agent.models.markdown import fold
from garmrr.agent.models.text import redact

SHOWN = 3000


@dataclass
class Proof:
    text: str
    command: str
    path: str | None
    content: str | None


@dataclass
class Fix:
    path: str
    first: int
    last: int
    content: str


def unpack(content):
    return f"printf %s {base64.b64encode(content.encode()).decode()} | base64 -d"


def script(revision, command, path, content, fix=None):
    steps = [f"rm -rf ../proof && cp -a ../{revision} ../proof && cd ../proof"]
    if fix:
        name = shlex.quote("./" + fix.path)
        lines = fix.content + "\n" * bool(fix.content)
        steps.append(f"{{ head -n {fix.first - 1} {name} && {unpack(lines)} && tail -n +{fix.last + 1} {name}; }} "
                     f"> ../fixed && cat ../fixed > {name}")
    if path:
        name = shlex.quote("./" + path)
        steps.append(f'mkdir -p "$(dirname {name})" && {unpack(content)} > {name}')
    return " && ".join(steps) + " || exit 125\n" + command


def exit_code(output):
    match = re.search(r"exit=(\d+)\s*\Z", output)
    return int(match[1]) if match else None


def verdict(head, base):
    if len(set(head)) > 1 or len(set(base)) > 1:
        return False, "flaky: repeated runs gave different results"
    broken = {None: "no exit code", 124: "timed out", 137: "was killed", 125: "could not be set up",
              126: "could not run", 127: "command not found"}
    for name, code in (("the pull request", head[0]), ("base", base[0])):
        if code in broken:
            return False, f"inconclusive: {broken[code]} on {name}"
    if head[0] and not base[0]:
        return True, "proven: passes on base and fails on the pull request"
    if not head[0]:
        return False, "not reproduced: passes on the pull request"
    return False, ("fails on both versions: the bug is not new, the test needs something the sandbox lacks, "
                   "or it covers code that base does not have")


def describe(command, content):
    lines = redact(command if content is None else f"{content.rstrip()}\n\n$ {command}")
    note = "This passes on the base branch and fails on this pull request."
    if "```" not in lines and "~~~" not in lines and len(lines) <= 3000:
        note += f"\n\n```\n{lines}\n```"
    return fold("How it was reproduced", note)
