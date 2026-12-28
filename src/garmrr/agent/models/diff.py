"""A pull request diff with every row numbered, as the agent sees it."""

import re

IMAGES = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".bmp", ".ico")
UNOPENED = "image, content not shown"
EMPTY = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"


def notice(file):
    if file.get("patch") or file.get("changes"):
        return None
    status = file.get("status")
    if status == "removed":
        return "deleted, it had no lines to show"
    if file.get("sha") == EMPTY:
        return f"{status}, the file is empty"
    if status and file["filename"].lower().endswith(IMAGES):
        return f"{UNOPENED}: {status}"
    return None


def changes(files):
    patches, anchors = [], {}
    for file in files:
        path, lines, old, new = file["filename"], [], None, None
        for row in file.get("patch", "").split("\n"):
            match = re.match(r"^@@ -(\d+)[0-9,]* \+(\d+)", row)
            if match:
                old = old_start = int(match[1])
                new = new_start = int(match[2])
            elif new is not None and row.startswith("-"):
                anchors[path, old, "LEFT"] = old_start
                row = f"{old} {row}"
                old += 1
            elif new is not None and row.startswith((" ", "+")):
                if row.startswith("+"):
                    anchors[path, new, "RIGHT"] = new_start
                else:
                    old += 1
                row = f"{new} {row}"
                new += 1
            lines.append(row)
        if new is None:
            anchors[path, None, "RIGHT"] = None
        patches.append([path, lines])
    return patches, anchors


SHOWN_ROWS = 12


def squash(text):
    return " ".join(text.split())


def edits(files):
    gained, lost = set(), set()
    for file in files:
        rows = (file.get("patch") or "").split("\n")
        new, old = ({squash(row[1:]) for row in rows if row.startswith(sign)} for sign in "+-")
        gained |= new - old
        lost |= old - new
    return gained, lost


def shown_fix(files, finding, evidence):
    gained, lost = edits(files)
    blocks = [(file["filename"], block) for file in files for block in changed_blocks(file.get("patch") or "")]
    real = {"+": gained, "-": lost}
    quoted = [(item["path"], "+", squash(item["code"].strip().splitlines()[0])[:200]) for item in evidence]
    for path, sign, code in [*quoted, (finding["path"], "-", (finding.get("code") or "")[:200])]:
        for block in (block for name, block in blocks if name == path and code):
            for at, (number, row) in enumerate(block):
                text = squash(row[1:])
                if row[0] == sign and text[:200] == code and text in real[sign]:
                    number = number or next((n for n, _ in block if n), None)
                    first = max(0, min(at - SHOWN_ROWS // 2, len(block) - SHOWN_ROWS))
                    return dict(path=path, line=number, rows=[r[:200] for _, r in block[first:first + SHOWN_ROWS]])
    return None


def changed_blocks(patch):
    blocks, new, inside = [], 0, False
    for row in patch.split("\n"):
        if hunk := re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", row):
            new, inside = int(hunk[1]), False
        elif row[:1] in ("+", "-"):
            if not inside:
                blocks.append([])
            blocks[-1].append((new if row[0] == "+" else None, row))
            new, inside = new + (row[0] == "+"), True
        elif row[:1] == " ":
            new, inside = new + 1, False
    return blocks


def patch_lines(patches):
    found = {}
    for path, rows in patches:
        for row in rows:
            if match := re.match(r"^(\d+) ([ +-])(.*)", row):
                found[path, "base" if match[2] == "-" else "head", int(match[1])] = match[3]
    return found


def fitting(files, room):
    shown, rest = [], []
    for file in files:
        size = len(file.get("patch") or "")
        (shown if room is None or size <= room else rest).append(file)
        if room is not None and size <= room:
            room -= size
    return shown, rest


def review_input(pr, files, rest=()):
    known = pr.get("reviewed_files", [])
    patches = changes(files)[0]
    anchors = changes([*files, *rest, *known])[1]
    data = dict(
        title=pr["title"],
        description=(pr.get("body") or "")[:10_000],
        review=pr.get("review", True),
        patches=patches,
        rules=pr.get("rules", []),
        guidance=pr.get("guidance", {}),
        already_reported=pr.get("prior", []),
        rejected_feedback=pr.get("rejected", []),
    )
    if commit := (pr.get("head") or {}).get("sha"):
        data["commit"] = commit
    if rest:
        data["more_files"] = [dict(path=f["filename"], rows=len(f["patch"].split("\n"))) for f in rest]
    if known:
        data["reviewed_files"] = [f["filename"] for f in known]
    if pr.get("open_findings"):
        data["open_findings"] = [
            {k: f[k] for k in ("id", "path", "line", "body", "replies") if k in f} for f in pr["open_findings"]]
    given = ("author", "issues", "commits", "conversation", "available_labels", "ask", "so_far")
    data.update({k: pr[k] for k in given if pr.get(k)})
    return data, anchors
