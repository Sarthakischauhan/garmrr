"""Write a review on its pull request: that it started, the findings and the overview."""

import json

from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.auth import GitHubError
from garmrr.server.models import presentation
from garmrr.server.settings import Settings


async def announce(target):
    await coordinator.guard()
    body = presentation.started(target.sha, target.shown)
    try:
        if not target.overview:
            return target.pull.comment(body)
        target.pull.edit_comment(target.overview["id"], body)
    except GitHubError as error:
        print(target.pull.path, "start not announced", type(error).__name__, flush=True)
    return target.overview


async def comment(target, comments):
    await coordinator.guard()
    target.pull.review(dict(commit_id=target.sha, event="COMMENT", comments=[
        presentation.inline(c, Settings.load().edge) for c in comments]), [])


async def reprice(target, total):
    body = presentation.repriced(target.shown, total)
    if body == target.shown:
        return
    await coordinator.guard()
    try:
        target.pull.edit_comment(target.overview["id"], body)
    except GitHubError as error:
        print(target.pull.path, "price not updated", type(error).__name__, flush=True)


async def post(target, comments, settled, event, body, labels):
    pull = target.pull
    await coordinator.guard()
    for finding in settled:
        resolved = pull.resolve(finding["thread"])
        pull.reply(finding["comment"], presentation.settled(finding, resolved))
    review = dict(commit_id=target.sha, event=event, comments=[presentation.inline(c, Settings.load().edge) for c in comments])
    if event == "REQUEST_CHANGES":
        review["body"] = presentation.BLOCKED
    event = pull.review(review, [r for r in target.reviews if r.get("state") in ("APPROVED", "CHANGES_REQUESTED")])
    if target.overview:
        pull.edit_comment(target.overview["id"], body)
    else:
        pull.comment(body)
    return event, pull.add_labels(labels)


def show(comments, body, outcome):
    for c in comments:
        finding = {k: c.get(k) for k in ("path", "line", "severity", "body")}
        print("dry run finding", json.dumps(finding, ensure_ascii=False), flush=True)
    print("dry run overview", body, sep="\n", flush=True)
    print("dry run verdict", json.dumps(outcome), flush=True)
