"""Choose the files of a change, open its code and let one agent work on it in one session."""

from fnmatch import fnmatchcase

from garmrr import agent
from garmrr.agent.codebase import open_codebase
from garmrr.agent.models.usage import input_use
from garmrr.agent.settings import Settings
from garmrr.agent.tracing import annotate, span
from garmrr.agent.version import harness


def file_rules(config, files):
    names = [file["filename"] for file in files]
    return config.get("rules", []) + [
        rule
        for scoped in config.get("path_rules", [])
        if any(fnmatchcase(name, scoped["path"]) for name in names)
        for rule in scoped["rules"]
    ]


def select(files, config):
    wanted = [f for f in files if not any(fnmatchcase(f["filename"], p) for p in config.get("exclude", []))]
    chosen = [{"filename": f["filename"], "patch": f["patch"]} for f in wanted if f.get("patch")]
    return chosen, len(wanted) - len(chosen), len(files) - len(wanted)


async def review_files(pr, files, sandbox=None, seconds=None, model=None, listen=None, history=None):
    with span("garmrr.review", review_id=pr.get("review_id", "")) as observation:
        annotate(observation, input={"title": pr.get("title"), "files": [f["filename"] for f in files]})
        async with open_codebase(pr, files, sandbox) as codebase:
            report = await agent.review(model or Settings.load().model, pr, files, codebase, seconds, listen, history)
        report["harness"] = harness()
        session = report.get("session") or {}
        used = [who.get("usage") or {} for who in (session, *(session.get("helpers") or ()))]
        annotate(observation, output=report, metadata=input_use(*used))
        return report


async def attend(profile, pr, files, sandbox=None, history=None):
    with span("garmrr.event", agent=profile.name, event=pr["event"]) as observation:
        annotate(observation, input={"title": pr.get("title"), "files": [f["filename"] for f in files]})
        async with open_codebase(pr, files, sandbox) as codebase:
            report = await agent.wake(Settings.load().model, profile, pr, files, codebase, history)
        annotate(observation, output=report["said"], metadata=input_use(report["session"]["usage"]))
        return report
