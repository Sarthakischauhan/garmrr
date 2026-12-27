"""Review the changes in this checkout."""

import subprocess

from garmrr.agent import review_files, select
from garmrr.agent.tracing import span


async def review(base):
    def git(*args):
        return subprocess.check_output(["git", *args])

    ref = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode().strip()
    names = git("diff", "--name-only", "--no-renames", "-z", ref, "--").decode().split("\0")
    files = []
    for path in filter(None, names):
        patch = git(
            "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "--no-renames", ref, "--", path
        ).decode(errors="replace")
        i = patch.find("\n@@ ")
        files.append({"filename": path, "patch": patch[i + 1 :] if i >= 0 else ""})
    chosen, skipped, _ = select(files, {})
    with span("garmrr.local_review", "chain"):
        report = await review_files({"title": "Local diff against " + ref}, chosen) if chosen else None
    return {"report": report, "skipped": skipped}
