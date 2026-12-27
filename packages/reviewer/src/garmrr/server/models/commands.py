"""What people can tell garmrr in PR comments, and the hidden markers it leaves in its own."""

import re

COMMANDS = ("/garmrr", "/garmr", "@garmrr", "@garmrr[bot]")

TRICKS = {"fetch": "review", "sniff": "full", "sit": "pause", "walk": "resume", "speak": "help"}

TRUSTED = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})

DISMISS = ("not an issue", "false positive", "won't fix", "wont fix", "ignore")


def keyword(word):
    return word.lower().strip(".,!?:")


def is_command(comment):
    name, *words = map(keyword, (comment.get("body") or "").split()[:2] or [""])
    if name not in COMMANDS:
        return False
    talking = name.startswith("@") and comment.get("in_reply_to_id") and words
    return not talking or words[0] in {*TRICKS, *TRICKS.values()}


def accepted(comments):
    said = (c for c in comments if c.get("author_association") in TRUSTED and is_command(c))
    return sorted(said, key=lambda c: (c.get("created_at") or "", c["id"]))


def trick(comment):
    word = keyword(" ".join(comment["body"].split()[1:2]))
    return TRICKS.get(word, word)


def commands(comments):
    request, full, paused, helps = 0, False, False, []
    for c in accepted(comments):
        kind = trick(c)
        if kind in ("pause", "resume"):
            paused = kind == "pause"
        elif kind == "help":
            helps.append(c["id"])
        else:
            request, full = c["id"], kind == "full"
    return request, full, paused, helps


def questions(comments, served):
    waiting = []
    for c in accepted(comments):
        if c["id"] in served:
            waiting = []
        elif trick(c) not in ("pause", "resume", "help") and focus(c["body"]):
            waiting.append(c)
    return waiting


def focus(body):
    words = body.split()[1:]
    if words and (word := keyword(words[0])) and TRICKS.get(word, word) in ("review", "full"):
        words = words[1:]
    return " ".join(words)[:500]


def review_markers(bodies):
    found = [re.search(r"<!-- garmrr:([0-9a-f]+):(\d+) -->", body) for body in bodies]
    return [(m[1], int(m[2])) for m in found if m]


def helped(bodies, kind="help"):
    return {int(i) for body in bodies for i in re.findall(rf"<!-- garmrr-{kind}:(\d+) -->", body)}
