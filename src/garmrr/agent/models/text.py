"""Make model output safe to post. Rewrite unsafe text, because dropping it would lose a real finding."""

import os
import re

MASK = "REDACTED"

ISSUED = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|(?<![A-Za-z0-9_-])(?:"
    r"gh[pousr]_[A-Za-z0-9_.-]{20,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|sk-(?=[A-Za-z_-]*[0-9])[A-Za-z0-9_-]{20,}|(?:AKIA|ASIA)[A-Z0-9]{16}|xox[abeprs]-[A-Za-z0-9-]{14,})",
    re.S,
)
ASSIGNED = re.compile(
    r"(?P<name>(?:password|passwd|secret|(?:api|access|private)[_-]?key|(?:access|auth)[_-]?token)['\"]?\s*[:=]\s*)"
    r"(?:(?P<quote>['\"])[^'\"\s]{8,}(?P=quote)|(?=[A-Za-z+/_=-]*[0-9])[A-Za-z0-9+/_=-]{8,}+(?![.(\[]))",
    re.I,
)
HOST = re.compile(r"(?:KEY|SECRET|TOKEN|PASSWORD)$")

NO_QUOTA = re.compile(r"insufficient[_ ]quota|spend limit|exceeded your current quota|credit balance is too low"
                      r"|no credits remaining|billing[_ ]hard[_ ]limit", re.I)


def out_of_quota(text):
    return bool(NO_QUOTA.search(text))


def redact(text):
    held = {v for k, v in os.environ.items() if HOST.search(k) and len(v) >= 12}
    for value in sorted(held, key=len, reverse=True):
        text = text.replace(value, MASK)
    text = ISSUED.sub(MASK, text)
    return ASSIGNED.sub(lambda m: m["name"] + (q := m["quote"] or "") + MASK + q, text)


def reason(exc):
    return f"{type(exc).__name__}: {' '.join(redact(str(exc)).split())[:300]}"


ACTIVE = re.compile(r"@|://|www\.|[<>]|\]\(|&#?\w+;", re.I)
SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
MARKUP = re.compile(r"(?P<code>(?<![^\s`*()\[\],;\\])[^\s`*()\[\],;\\]*(?:@|://|www\.)[^\s`*()\[\],;\\]*)|[<>&\\`\[]", re.I)
MARKER = re.compile(r"<!--\s*(/?garmrr)", re.I)
ESCAPES = {"<": "&lt;", ">": "&gt;", "&": "&amp;"}


def escape(match):
    if not match["code"]:
        return ESCAPES.get(match[0]) or "\\" + match[0]
    code = match["code"].rstrip(".:!?")
    return f"`{code}`" + match["code"][len(code):]


def guard(line):
    line, parts, end = MARKER.sub(r"<!- \1", line), [], 0
    for span in SPAN.finditer(line):
        parts += [MARKUP.sub(escape, line[end:span.start()]), span[0]]
        end = span.end()
    parts.append(MARKUP.sub(escape, line[end:]))
    joined = ""
    for part in filter(None, parts):
        joined += " " * (joined.endswith("`") and part.startswith("`")) + part
    return joined


def inert(text):
    if not ACTIVE.search(text):
        return text
    return "\n\n".join(guard(" ".join(p.split())) for p in re.split(r"\n\s*\n", text))


def sanitize(text):
    return inert(redact(text))
