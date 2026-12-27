"""A finding as a comment GitHub will accept."""

from garmrr.agent.models.text import inert, redact, sanitize

SIDES = {"head": "RIGHT", "base": "LEFT"}
LIMITS = {"title": 120, "explanation": 400, "fix": 200}
MOST = 20


def summarize(summary):
    if not isinstance(summary, str) or not summary.strip():
        return "Summary unavailable."
    return inert(" ".join(redact(summary).split())[:400])


def ranges(numbers):
    found = []
    for n in sorted(numbers):
        if found and n == found[-1][1] + 1:
            found[-1][1] = n
        else:
            found.append([n, n])
    shown = [str(a) if a == b else f"{a}-{b}" for a, b in found]
    return ", ".join(shown[:MOST]) + (", and more" if len(shown) > MOST else "")


def allowed(path, anchors):
    sides = {name: [n for p, n, s in anchors if p == path and s == side] for name, side in SIDES.items()}
    if lines := [f"with side {name}: {ranges(numbers)}" for name, numbers in sides.items() if numbers]:
        return f"Changed lines here {'; '.join(lines)}"
    files = sorted({p for p, _, _ in anchors})
    return f"This file did not change. Changed files: {', '.join(files[:MOST])}" + (", and more" if len(files) > MOST else "")


def comment(finding, anchors, proof=None):
    path, line, side = finding["path"], finding["line"], SIDES.get(finding.get("side") or "head")
    if side is None:
        raise ValueError('side must be "head" for an added line or "base" for a removed line')
    if (path, None, "RIGHT") in anchors:
        if finding.get("suggestion") is not None:
            raise ValueError(f"{path} has no changed lines, so describe the fix and omit suggestion")
        line, side, finding = None, "RIGHT", dict(finding, start_line=None)
    elif type(line) is not int or (path, line, side) not in anchors:
        raise ValueError(f"{path}:{line} is not a changed line. {allowed(path, anchors)}. If the bug shows elsewhere, use the "
                         "changed line that causes it")
    if finding["severity"] not in ("high", "medium"):
        raise ValueError("severity must be high or medium")
    text = {}
    for name, limit in LIMITS.items():
        value = finding.get(name)
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise ValueError(f"{name} must be 1 to {limit} characters")
        text[name] = sanitize(value.strip())
    result = dict(path=path, line=line, side=side, severity=finding["severity"], proven=proof is not None)
    start = finding.get("start_line")
    if start == line:
        start = None
    if start is not None:
        if side == "LEFT" or type(start) is not int or not anchors[path, line, side] <= start < line:
            raise ValueError("start_line must be earlier than line in the same head hunk")
        result.update(start_line=start, start_side=side)
    title = " ".join(text["title"].split()).rstrip(".")
    body = f"**{title}**\n\n{text['explanation']}\n\n{text['fix']}"
    if (suggestion := finding.get("suggestion")) is not None:
        first = line if start is None else start
        if side == "LEFT" or line - first >= 20 or not all((path, n, side) in anchors for n in range(first, line + 1)):
            raise ValueError("suggestion may only replace up to 20 added lines, never context")
        if not isinstance(suggestion, str) or len(suggestion) > 2000 or "```" in suggestion:
            raise ValueError("suggestion must be under 2000 characters without code fences")
        if redact(suggestion) != suggestion:
            raise ValueError("suggestion must not contain credentials")
        body += "\n\n```suggestion\n" + (suggestion + "\n" if suggestion else "") + "```"
    if proof:
        body += "\n\n" + proof
    return dict(result, body=body)


def heading(body):
    return " ".join(body.split("\n", 1)[0].strip("* .").casefold().split())


def rank(comments):
    return sorted(comments, key=lambda c: (c["severity"] != "high", not c.get("proven")))
