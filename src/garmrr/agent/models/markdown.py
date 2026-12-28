"""Markdown for GitHub that a model may write freely, without letting it link, mention, embed or fake anything."""

import re
from pathlib import PurePosixPath

from garmrr.agent.models.text import MARKER, guard, redact

LEAD = r"\s*(?P<quote>(?:>\s?)*)\s*(?:(?:[-*+]|\d{1,3}[.)])\s+)?"
OPEN = re.compile(rf"(?P<lead>{LEAD})(?P<fence>`{{3,}}|~{{3,}})(?P<info>[^`]*)")
LATE = re.compile(r"(?P<text>(?:(?!```).)*\S)\s*(?P<fence>`{3,})(?P<info>[^`\s]*)")
QUOTED = re.compile(r"\s*>\s?")
CITED = re.compile(r"(\d+):(\d+):(\S+)")
DRAWN = {"geojson", "math", "mermaid", "stl", "suggestion", "topojson"}
BLOCK = re.compile(r"\s*(?:[-*+]\s+|\d{1,3}[.)]\s+|#{1,6}\s+|>\s?)?"
                   r"(?:\[[ xX]\]\s+|\[!(?:NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$)?")
RULER = re.compile(r"[\s>|:+*-]*-[\s|:-]*")


def prose(text, limit):
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        raise ValueError(f"write 1 to {limit} characters")
    if re.search(r"</?(?:details|summary)", text, re.I):
        raise ValueError("leave out <details>")
    return written(text)


def written(text):
    """Every code block is opened and closed again on lines of its own, so GitHub sees the same blocks as this does."""
    rows = redact(text).strip().splitlines()
    table = any(RULER.fullmatch(row) for row in rows)
    lines = []
    while rows:
        row = rows.pop(0)
        if opened := OPEN.fullmatch(row):
            lines += block(rows, opened["fence"], opened["info"], opened["quote"].count(">"), len(opened["lead"]))
        elif opened := LATE.fullmatch(row):
            lines += [line(opened["text"], table), *block(rows, opened["fence"], opened["info"])]
        else:
            lines.append(line(row, table))
    return "\n".join(lines)


def block(rows, fence, info, quotes=0, width=0):
    code, end = [], re.compile(rf"\s*{fence[0]}{{{len(fence)},}}\s*")
    while rows:
        row = rows[0]
        for _ in range(quotes):
            row = row[mark.end():] if row is not None and (mark := QUOTED.match(row)) else None
        if row is None:
            break
        rows.pop(0)
        if end.fullmatch(row):
            break
        code.append(MARKER.sub(r"<!- \1", row if quotes else re.sub(rf"^\s{{0,{width}}}", "", row)))
    ticks = "`" * max(3, 1 + max(map(len, re.findall("`+", "\n".join(code))), default=0))
    cited = CITED.fullmatch(info.strip())
    where = [guard(f"`{cited[3]}:{cited[1]}-{cited[2]}`"), ""] if cited else []
    return [*where, ticks + language(cited[3] if cited else info), *code, ticks]


def language(info):
    word = (info.split() or [""])[0]
    word = PurePosixPath(word).suffix[1:] or word
    return word if re.fullmatch(r"[\w+#-]+", word) and word.lower() not in DRAWN else ""


def line(row, table):
    start = BLOCK.match(row)[0]
    rest = row[len(start):]
    start = re.sub(r"(?<!#)#{1,2}(?=\s)", "###", start) if start.lstrip().startswith("#") else start
    if not table:
        return start + plain(rest)
    cells = rest.replace("\\|", "\0").split("|")
    return start + "|".join(plain(c) for c in cells).replace("\0", "\\|")


def plain(text):
    return guard(text).replace("~~~", "\\~~~")


def fold(title, text):
    return f"<details><summary>{title}</summary>\n\n{text}\n\n</details>"
