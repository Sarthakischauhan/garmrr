"""Code the agent quotes to back up what it says. A quote counts only if the source really has it."""

from fnmatch import fnmatchcase

from garmrr.agent.models.diff import squash

NEARBY = 2
TESTS = ("test_*", "*_test.*", "*.test.*", "*.spec.*")
TEST_DIRS = {"tests", "test", "__tests__"}


def is_test(rel):
    parts = rel.split("/")
    return any(fnmatchcase(parts[-1], p) for p in TESTS) or bool(TEST_DIRS & set(parts[:-1]))


async def check(cite, evidence):
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("cite at least one line of code as evidence")
    for item in evidence:
        path, revision, line, code = (item.get(k) for k in ("path", "revision", "line", "code"))
        if revision not in ("head", "base") or type(line) is not int or line < 1 or not str(code or "").strip():
            raise ValueError("evidence needs path, revision (head or base), line and code")
        found = await cite(path, revision, max(1, line - NEARBY), line + NEARBY)
        wanted = squash(str(code).strip().splitlines()[0])[:200]
        if not any(wanted in squash(text) for text in found.values()):
            shown = found.get(line)
            raise ValueError(f"{path}@{revision}:{line} does not contain that code"
                             + (f". It reads: {shown.strip()}" if shown is not None else ""))


def schema(*revisions):
    return {"type": "array", "minItems": 1, "items": {
        "type": "object", "required": ["path", "revision", "line", "code"], "properties": {
            "path": {"type": "string", "description": "File"},
            "revision": {"type": "string", "enum": list(revisions)},
            "line": {"type": "integer", "minimum": 1, "description": "Line"},
            "code": {"type": "string", "description": "That line, copied exactly"},
        }}}
