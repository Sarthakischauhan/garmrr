"""Answer replies to garmrr's review comments."""

from garmrr import agent
from garmrr.agent import OutOfQuota, tracing
from garmrr.agent.models.text import reason
from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.auth import GitHubError
from garmrr.server.adapters.github.content import read
from garmrr.server.adapters.github.pull_request import mine
from garmrr.server.models import presentation
from garmrr.server.models.commands import DISMISS, TRUSTED, is_command
from garmrr.server.settings import Settings

MOST = 3


async def answer(pull, store, pr, publish, comments):
    if pr["draft"] or pr.get("state", "open") != "open":
        return
    waiting = [thread for thread in unanswered(comments) if not store.is_answered(thread[-1]["id"])]
    for thread in waiting[:MOST]:
        finding, last = thread[0], thread[-1]
        try:
            with tracing.span("garmrr.reply", "chain", **tracing.pull_request(pull, pr, publish)) as observation:
                tracing.annotate(observation, input=last["body"])
                text = presentation.reply(await agent.answer(Settings.load().model, question(pull, pr, thread)))
                tracing.annotate(observation, output=text)
                if publish:
                    await coordinator.guard()
                    pull.reply(finding["id"], text)
                store.mark_answered(last["id"])
                print(pull.path, "answered", last["id"], "live" if publish else "dry run", flush=True)
        except OutOfQuota:
            raise
        except Exception as error:
            print(pull.path, "thread", finding["id"], reason(error), flush=True)


def unanswered(comments):
    threads = {}
    for c in sorted(comments, key=lambda c: c["id"]):
        threads.setdefault(c.get("in_reply_to_id") or c["id"], []).append(c)
    for finding_id, thread in threads.items():
        last = thread[-1]
        text = " ".join((last.get("body") or "").lower().split()).strip(" .!")
        if (
            thread[0]["id"] == finding_id
            and mine(thread[:1])
            and len(thread) > 1
            and last.get("author_association") in TRUSTED
            and not mine([last])
            and (last.get("user") or {}).get("type") != "Bot"
            and text
            and text not in DISMISS
            and not is_command(last)
        ):
            yield thread


def question(pull, pr, thread):
    finding = thread[0]
    return dict(
        question=thread[-1]["body"][:2000],
        thread=[dict(role="reviewer" if m is finding or mine([m]) else "user", body=presentation.plain(m.get("body"))[:2000])
                for m in [finding, *thread[1:][-7:]]],
        path=finding.get("path"),
        diff_hunk=(finding.get("diff_hunk") or "")[:4000],
        current_code=current_code(pull, pr["head"]["sha"], finding),
        title=pr["title"],
    )


def current_code(pull, sha, comment):
    try:
        text = read(pull.api, pull.root, sha, comment["path"])
    except GitHubError as error:
        print(pull.path, "current code unavailable", type(error).__name__, flush=True)
        return None
    if text is None:
        return None
    start = max(0, (comment.get("line") or comment.get("original_line") or 1) - 61)
    rows = text.splitlines()[start:start + 120]
    return "\n".join(f"{n} {row}" for n, row in enumerate(rows, start + 1))[:8000]
