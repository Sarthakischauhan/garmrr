"""Run one review of a pull request within its time, and turn the agent's report into what garmrr posts."""

import time
from dataclasses import dataclass, field

from garmrr.agent.models.usage import spent
from garmrr.agent.session import review_files
from garmrr.agent.settings import policy

SO_FAR = "showing what was found so far"
UNFINISHED = "The reviewer ended without handing in a complete review"


@dataclass
class Result:
    review: str | None = None
    reply: str | None = None
    heard: list = field(default_factory=list)
    comments: list = field(default_factory=list)
    model: str | None = None
    labels: list = field(default_factory=list)
    settled: list = field(default_factory=list)
    unsettled: list = field(default_factory=list)
    warnings: set = field(default_factory=set)
    helpers: list = field(default_factory=list)
    spent: dict | None = None
    reviewed: int = 0
    unread: int = 0


async def review(pr, files, record, sandbox, started, found=None, listen=None, memory=None):
    seconds = policy().worker.review_seconds
    if seconds is not None:
        seconds -= time.monotonic() - started
        if seconds <= 0:
            late = f"Time limit reached, {SO_FAR}"
            return Result() if not pr["review"] else Result(review=pr.get("so_far"), warnings={late}, unread=len(files))
    report = await review_files(pr, files, sandbox, seconds, found=found, listen=listen, memory=memory)
    record["session"] = {k: report.get(k) for k in ("rejected", "coverage", "harness", "session", "stopped", "unread")}
    session, stopped = report.get("session") or {}, report.get("stopped")
    sessions = [dict(session, profile="reviewer"), *(session.get("helpers") or ())]
    for who in sessions:
        usage = who.get("usage") or {}
        print("usage", who["profile"], "input", usage.get("prompt_tokens"), "cached", usage.get("cache_read_tokens"),
              "output", usage.get("completion_tokens"), flush=True)
    warnings = {*pr.get("notes", ()), (report.get("coverage") or {}).get("warning"),
                stopped and f"Stopped at {stopped}, {SO_FAR}",
                None if stopped or report.get("finished", True) else UNFINISHED}
    unread = len(report.get("unread") or ())
    talked = pr.get("ask") or report.get("heard")
    fallback = (pr.get("so_far") or (None if stopped or talked else report["summary"])) if pr["review"] else None
    handed = report.get("finished", True) or pr["review"]
    return Result(
        review=handed and report.get("review") or fallback,
        reply=report.get("reply"), heard=report.get("heard") or [],
        comments=[dict(c, model=session.get("model")) for c in report["comments"]], model=session.get("model"),
        labels=report.get("labels") or [], settled=report.get("settled") or [],
        unsettled=report.get("unsettled") or [], warnings=warnings - {None},
        helpers=[who["profile"] for who in sessions[1:]], spent=spent(sessions), reviewed=len(files) - unread, unread=unread)
