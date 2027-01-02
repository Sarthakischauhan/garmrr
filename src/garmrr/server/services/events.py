"""Wake the small agents that a repository keeps for an event. Each has its own session and may say one thing, or nothing."""

import time

from garmrr.agent.models.text import reason
from garmrr.agent.models.usage import spent
from garmrr.agent.session import attend, select
from garmrr.agent.settings import policy
from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.content import load_config
from garmrr.server.adapters.github.pull_request import mine
from garmrr.server.models import presentation
from garmrr.server.models.commands import commands
from garmrr.server.services import brief, profiles, skills
from garmrr.server.services.target import Target


async def wake(pull, store, pr, event, publish, token):
    target = Target(pull, store, pr, publish, token, 0, [], None, commits=False)
    found, _ = profiles.load(pull, target.base)
    due = [who for who in found.values() if event in who.wakes and not store.is_done(key(target, who, event))]
    due = sorted(due, key=lambda who: who.name)[:policy().events.agents]
    if not due:
        return
    comments = pull.conversation()
    _, _, paused, _ = commands(comments)
    config = load_config(pull.api, pull.root, target.base)
    files, *_ = select(pull.files(target.base, target.sha), config)
    if paused or not files:
        return
    known, _ = skills.load(pull, target.base, due)
    failed = None
    for who in due:
        said = next((c for c in mine(comments) if presentation.badge(who.name) in (c.get("body") or "")), None)
        try:
            await run(target, who, event, config, files, known, said)
        except Exception as error:
            print(pull.path, who.name, reason(error), flush=True)
            failed = failed or error
    if failed:
        raise failed


def key(target, who, event):
    return f"{event}:{who.name}:{target.scope}:{target.sha}"


async def run(target, who, event, config, files, known, said):
    pull = target.pull
    pr = dict(target.pr, event=event, exclude=config.get("exclude", []), skills=known, commits=pull.commits())
    machine, _ = brief.open_source(target, pr, files)
    with target.store.run(pull.path, target.sha) as record:
        started = time.monotonic()
        async with machine as sandbox:
            report = await attend(who, pr, files, sandbox, brief.history(target, who.name))
        record["session"] = dict(session=report["session"], stopped=report["stopped"], agent=who.name)
        record["status"] = "answered" if report["said"] else "quiet"
        if report["said"]:
            body = presentation.spoken(who, event, report["said"], spent([report["session"]]))
            if not target.publish:
                print(body, flush=True)
            else:
                await coordinator.guard()
                pull.edit_comment(said["id"], body) if said else pull.comment(body)
        target.store.mark_done(key(target, who, event))
        print(pull.path, who.name, event, record["status"], f"{time.monotonic() - started:.0f}s", flush=True)
