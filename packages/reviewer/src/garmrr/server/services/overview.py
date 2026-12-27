"""Keep the overview right between reviews, when someone resolves or reopens a conversation."""

from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.content import load_config
from garmrr.server.adapters.github.pull_request import mine
from garmrr.server.models import presentation, verdict
from garmrr.server.models.commands import review_markers
from garmrr.server.services.feedback import still_open


def latest(ours):
    return next((c for c in reversed(ours) if review_markers([c.get("body") or ""])
                 or presentation.STARTED[0] in (c.get("body") or "")), None)


async def recount(pull, pr):
    shown, sha = latest(mine(pull.conversation())), pr["head"]["sha"]
    body = (shown or {}).get("body") or ""
    if pr["state"] != "open" or pr["draft"] or presentation.STARTED[0] in body or \
            [commit for commit, _ in review_markers([body])] != [sha]:
        return
    found = still_open(pull, pr)
    if found is None:
        raise RuntimeError("GitHub did not say which findings are open")
    decision = verdict.decide([f["severity"] for f in found], verdict.COMPLETE in body)
    event = verdict.event(decision, load_config(pull.api, pull.root, pr["base"]["sha"]), pr)
    await coordinator.guard()
    standing = [r for r in mine(pull.reviews()) if r.get("state") in ("APPROVED", "CHANGES_REQUESTED")]
    review = dict(commit_id=sha, event=event, comments=[])
    if event == "REQUEST_CHANGES":
        review["body"] = presentation.BLOCKED
    if not pull.is_current(sha):
        return
    pull.review(review, standing)
    if (counted := presentation.recounted(body, decision, found)) != body:
        pull.edit_comment(shown["id"], counted)
    print(pull.path, sha[:8], len(found), "findings open after a conversation changed", flush=True)
