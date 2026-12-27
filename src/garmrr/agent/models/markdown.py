"""Markdown for GitHub that a model may write freely, without letting it link, mention, embed or fake anything."""

import re

from garmrr.agent.models.text import guard, redact

FENCE = re.compile(r"```([\w+-]*)")
DRAWN = {"geojson", "math", "mermaid", "stl", "suggestion", "topojson"}
BLOCK = re.compile(r"\s*(?:[-*+]\s+|\d{1,3}[.)]\s+|#{1,6}\s+|>\s?)?"
                   r"(?:\[[ xX]\]\s+|\[!(?:NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]$)?")
RULER = re.compile(r"[\s>|:+*-]*-[\s|:-]*")


def prose(text, limit):
    if not isinstance(text, str) or not text.strip() or len(text) > limit:
        raise ValueError(f"write 1 to {limit} characters")
    if re.search(r"</?(?:details|summary)", text, re.I):
        raise ValueError("leave out <details>")
    rows = redact(text).strip().splitlines()
    table = any(RULER.fullmatch(row) for row in rows)
    lines, code = [], False
    for row in rows:
        fence = FENCE.fullmatch(row.rstrip())
        if fence and not (code and fence[1]):
            if fence[1].lower() in DRAWN:
                raise ValueError(f"{fence[1]} blocks are not supported")
            code = not code
        elif "```" in row or "~~~" in row:
            raise ValueError("put ``` at the start of a line of its own, and do not nest code blocks")
        elif code and "<!--" in row:
            raise ValueError("leave HTML comments out of code blocks")
        elif not code:
            row = line(row, table)
        lines.append(row)
    if code:
        raise ValueError("close the code block")
    return "\n".join(lines)


def line(row, table):
    start = BLOCK.match(row)[0]
    rest = row[len(start):]
    start = re.sub(r"(?<!#)#{1,2}(?=\s)", "###", start) if start.lstrip().startswith("#") else start
    if not table:
        return start + guard(rest)
    cells = rest.replace("\\|", "\0").split("|")
    return start + "|".join(guard(c) for c in cells).replace("\0", "\\|")


def fold(title, text):
    return f"<details><summary>{title}</summary>\n\n{text}\n\n</details>"
