"""What people say to garmrr, before a run and during one: who still waits, passing it on, and the reply."""

import asyncio
import re
from dataclasses import dataclass

from garmrr.agent.models.text import reason
from garmrr.server.adapters import coordinator
from garmrr.server.adapters.github.auth import GitHubError
from garmrr.server.adapters.github.pull_request import mine
from garmrr.server.models import presentation
from garmrr.server.models.commands import TRUSTED, helped, is_ask, is_command, is_dismissal, is_recent, questions

MOST, REMEMBERED, LONGEST = 3, 12, 4000
EYES, DONE = "eyes", "hooray"


@dataclass(frozen=True)
class Ask:
    comments: list
    earlier: list

    @property
    def root(self):
        return place(self.comments[-1])

    @property
    def data(self):
        last = self.comments[-1]
        return dict(
            request=last["body"][:LONGEST],
            thread=[dict(who="garmrr" if mine([c]) else (c.get("user") or {}).get("login"), body=text(c))
                    for c in self.earlier[-REMEMBERED:]],
            **({"path": last["path"], "line": last.get("line") or last.get("original_line"),
                "diff_hunk": (last.get("diff_hunk") or "")[:LONGEST]} if self.root else {}),
        )


def place(comment):
    return (comment.get("in_reply_to_id") or comment["id"]) if "path" in comment else None


def text(comment):
    return re.sub(r"<!--.*?-->\n?", "", presentation.plain(comment.get("body")), flags=re.S).strip()[:LONGEST]


def waiting(conversation, comments, store):
    served = helped([c.get("body") or "" for c in mine(comments)], "answer")

    def open_ask(c, finding=False):
        return (c.get("author_association") in TRUSTED and (c.get("user") or {}).get("type") != "Bot" and not mine([c])
                and (is_ask(c) or finding and not is_command(c) and not is_dismissal(c))
                and is_recent(c) and c["id"] not in served and not store.is_answered(c["id"]))

    talk = known(conversation)
    asks = [Ask([c], [e for e in talk if e["id"] < c["id"]]) for c in talk if open_ask(c)]
    threads = {}
    for c in sorted(comments, key=lambda c: c["id"]):
        if "path" in c:
            threads.setdefault(c.get("in_reply_to_id") or c["id"], []).append(c)
    for root, thread in threads.items():
        finding = thread[0]["id"] == root and bool(mine(thread[:1]))
        if found := [c for c in thread if open_ask(c, finding)]:
            asks.append(Ask(found, [c for c in known(thread) if c["id"] < found[-1]["id"]]))
    return sorted(asks, key=lambda ask: ask.comments[-1].get("created_at") or "")[:MOST]


def instructed(comments, reviewed, store):
    """What people wrote after `/garmrr review` or `/garmrr full`, if no review covered it yet."""
    served = helped([c.get("body") or "" for c in mine(comments)], "answer")
    asked = [c for c in questions(comments, reviewed) if c["id"] not in served and not store.is_answered(c["id"])]
    return Ask(asked, asked[:-1]) if asked else None


def known(comments):
    return sorted((c for c in comments if c.get("author_association") in TRUSTED or mine([c])), key=lambda c: c["id"])


def discussed(comments):
    """What the team and garmrr said on the pull request, without commands and garmrr's own overview."""
    talk = [c for c in known(comments) if not is_command(c) and (not mine([c]) or helped([c.get("body") or ""], "answer"))]
    return [dict(who=(c.get("user") or {}).get("login"), body=text(c)) for c in talk[-REMEMBERED:]]


class Listener:
    """Hands the agent what people add while it works. One run replies in one place, the rest waits for its own job."""

    def __init__(self, pull, store, publish, ask=None):
        self.pull, self.store, self.publish = pull, store, publish
        self.known = {c["id"] for c in ask.comments} if ask else set()
        self.places = {ask.root} if ask else set()
        self.sent = {}

    async def listen(self, send):
        while lease := coordinator.active.get():
            if lease.nudged.is_set():
                lease.nudged.clear()
                try:
                    await self.pass_on(send)
                except GitHubError as error:
                    print(self.pull.path, "new comments not read", reason(error), flush=True)
            await asyncio.sleep(1)

    async def pass_on(self, send):
        talk = await asyncio.to_thread(self.pull.conversation)
        inline = await asyncio.to_thread(self.pull.diff_comments)
        for ask in waiting(talk, talk + inline, self.store):
            for c in ask.comments:
                if c["id"] in self.known or self.places and ask.root not in self.places:
                    continue
                self.places.add(ask.root)
                self.known.add(c["id"])
                self.sent[c["id"]] = c
                await send(c["id"], Ask([c], [e for e in ask.earlier if e["id"] < c["id"]]).data)
                if self.publish:
                    acknowledge(self.pull, [c])


def acknowledge(pull, orders):
    if not orders:
        return
    try:
        if not any(r["content"] in (EYES, DONE) for r in mine(pull.reactions(orders[-1]))):
            pull.react(orders[-1], EYES)
    except GitHubError as error:
        print(pull.path, "command not acknowledged", type(error).__name__, flush=True)


def finish(pull, orders):
    try:
        for order in orders:
            if order is not orders[-1] and not (order.get("reactions") or {}).get(EYES):
                continue
            for eyes in [r for r in mine(pull.reactions(order)) if r["content"] == EYES]:
                pull.react(order, DONE)
                pull.unreact(order, eyes)
    except GitHubError as error:
        print(pull.path, "command not marked as done", type(error).__name__, flush=True)


async def respond(pull, store, publish, comments, answer):
    ids, root = [c["id"] for c in comments], place(comments[-1])
    if publish:
        await coordinator.guard()
        body = presentation.said(ids, [] if root else [c["body"][:LONGEST] for c in comments], answer)
        pull.reply(root, body) if root else pull.comment(body)
    else:
        print("dry run answer", answer, sep="\n", flush=True)
    for id in ids:
        store.mark_answered(id)
    print(pull.path, "answered", *ids, "live" if publish else "dry run", flush=True)
