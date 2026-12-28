"""What the agent hands in at the end: the text people read first, its comments on the code, and earlier findings to close.

Its `notes` are for itself. They are kept because the call is part of the session, so nothing here has to store them.
"""

from core_harness import Tool

from garmrr.agent.models.comment import LIMITS, comment, heading
from garmrr.agent.models.diff import edits, squash
from garmrr.agent.models.evidence import check, is_test, schema
from garmrr.agent.models.markdown import prose
from garmrr.agent.models.text import sanitize

SHORTEST, REVIEW, CHECK, REASON, NOTE = 200, 800, 160, 300, 300
OPTIONAL = {"side", "start_line", "suggestion"}
MOST_LABELS, MOST_CHECKS, MOST_NOTES = 3, 4, 12


def room(rows):
    return min(REVIEW, SHORTEST + 4 * rows)


class Finish:
    def __init__(self, cite, anchors=(), labels=(), findings=(), prior=(), limit=REVIEW,
                 only_high=False, reviewing=True, remembers=False):
        self.cite, self.anchors, self.limit = cite, anchors, limit
        self.only_high, self.reviewing = only_high, reviewing
        self.known = {(p.get("path"), heading(p.get("body") or "")) for p in prior}
        self.names = {item["name"].casefold(): item["name"] for item in labels}
        self.open = {f["id"]: f for f in findings}
        self.remembers, self.misplaced = remembers, False
        self.text, self.checked, self.comments, self.labels, self.settled = None, [], [], [], []

    @property
    def review(self):
        listed = "\n".join(["**Checked**\n", *(f"- {line}" for line in self.checked)]) if self.checked else None
        return "\n\n".join(filter(None, [self.text, listed])) or None

    @property
    def done(self):
        return bool(self.text and self.checked and not self.misplaced)

    async def finish(self, review=None, checked=None, comments=None, labels=None, close=None, notes=None):
        wrong = []
        for part in (self.write(review), self.cover(checked), self.place(comments), self.label(labels),
                     *map(self.settle, close or ())):
            try:
                await part
            except (ValueError, TypeError, AttributeError) as error:
                wrong.append(str(error))
        return f"refused: {'; '.join(wrong)}. Everything else is saved" if wrong else "accepted"

    async def write(self, review):
        if review is None and (self.text or not self.reviewing):
            return
        self.text = prose(review, self.limit)

    async def cover(self, checked):
        if checked is None and (self.checked or not self.text and not self.reviewing):
            return
        if not isinstance(checked, list) or not 1 <= len(checked) <= MOST_CHECKS or not all(isinstance(c, str) for c in checked):
            raise ValueError(f"checked: list 1 to {MOST_CHECKS} things you checked and what you found")
        try:
            self.checked = [prose(" ".join(line.split()), CHECK) for line in checked]
        except ValueError as error:
            raise ValueError(f"checked: {error} for each") from None

    async def place(self, comments):
        if comments is None:
            return
        if not isinstance(comments, list):
            raise ValueError("comments must be a list")
        placed, wrong = {}, []
        for n, item in enumerate(comments, 1):
            try:
                found = comment({k: v for k, v in item.items() if v or k not in OPTIONAL}, self.anchors)
            except ValueError as error:
                wrong.append(f"comment {n}: {error}")
            except (KeyError, TypeError, AttributeError) as error:
                wrong.append(f"comment {n} is malformed ({error})")
            else:
                name = found["path"], heading(found["body"])
                if name not in self.known and (found["severity"] == "high" or not self.only_high):
                    placed[name] = found
        self.comments, self.misplaced = list(placed.values()), bool(wrong)
        if wrong:
            raise ValueError("; ".join(wrong) + ". Hand in all comments again, the right ones too")

    async def label(self, names):
        if names is None:
            return
        if not isinstance(names, list) or len(names) > MOST_LABELS or not all(isinstance(n, str) for n in names):
            raise ValueError(f"labels must be a list of at most {MOST_LABELS} names")
        if unknown := [n for n in names if n.casefold() not in self.names]:
            raise ValueError(f"labels: {', '.join(unknown)} not in available_labels")
        self.labels = list(dict.fromkeys(self.names[n.casefold()] for n in names))

    async def settle(self, item):
        id, outcome, reason, evidence = (item.get(k) for k in ("id", "outcome", "reason", "evidence"))
        if any(done["id"] == id for done in self.settled):
            return
        try:
            if id not in self.open:
                raise ValueError("not in open_findings")
            finding = self.open[id]
            if outcome not in ("fixed", "not_a_bug"):
                raise ValueError("outcome must be fixed or not_a_bug")
            if not isinstance(reason, str) or not reason.strip() or len(reason) > REASON:
                raise ValueError(f"reason must be 1 to {REASON} characters")
            await check(self.cite, evidence)
            if any(quote["revision"] != "head" for quote in evidence):
                raise ValueError("quote code from head")
            if outcome == "fixed" and not changed(finding, evidence):
                raise ValueError("nothing you quoted changed since the finding, and a new test fixes nothing. Quote a whole line "
                                 "of the change that fixes it. If the code was right all along, the outcome is not_a_bug. If "
                                 "only its indentation changed, leave the finding open")
        except ValueError as error:
            raise ValueError(f"{id}: {error}") from None
        self.settled.append(dict(id=id, outcome=outcome, reason=sanitize(reason.strip()), evidence=counted(finding, evidence)))

    def tool(self):
        text = lambda words, **more: {"type": "string", "description": words, **more}  # noqa: E731
        number = lambda words: {"type": "integer", "minimum": 1, "description": words}  # noqa: E731
        properties = {
            "review": text("What the reader sees first, in the form that suits this pull request. Lists, tables, quotes and code "
                           "blocks work. Links, mentions, images, HTML and diagrams do not", maxLength=self.limit),
            "checked": {"type": "array", "minItems": 1, "maxItems": MOST_CHECKS, "description": (
                "What you checked and what you found, listed under review. Most important first"),
                "items": text("One short line, such as: Two saves at once in `store.py`: the lock covers both", maxLength=CHECK)},
            "comments": {"type": "array", "description": "The bugs you found, each posted on its line", "items": {
                "type": "object", "required": ["path", "line", "severity", "title", "explanation"], "properties": {
                    "path": text("Changed file to comment on"),
                    "line": number("Changed line, as numbered in the patches. Use 1 for a file without numbered lines"),
                    "side": {"type": "string", "enum": ["head", "base"],
                             "description": "head for an added line (default), base for a removed line"},
                    "start_line": number("First line of the range, in the same head hunk. Omit for one line"),
                    "severity": {"type": "string", "enum": ["high", "medium"], "description": (
                        "high: loses or corrupts data, opens a security hole or breaks a main path. medium: everything else")},
                    "title": text("What breaks, in one short sentence", maxLength=LIMITS["title"]),
                    "explanation": text("When it happens, what goes wrong and how to fix it, in a few short sentences",
                                        maxLength=LIMITS["explanation"]),
                    "suggestion": text("Code the author can apply with one click. Replaces every line from start_line to line, "
                                       "so include them all with their indentation"),
                }}},
        }
        if self.remembers:
            properties["notes"] = {"type": "array", "maxItems": MOST_NOTES, "description": (
                "For yourself, the next time you are woken. Nobody else sees them. Ideas you dropped, each with the line that "
                "disproved it. What you traced and how it ended. What you still doubt"), "items": text(
                "One idea or path, with file and line", maxLength=NOTE)}
        if self.names:
            properties["labels"] = {"type": "array", "maxItems": MOST_LABELS, "items": {"type": "string"},
                                    "description": "Names from available_labels that clearly describe the whole pull request"}
        if self.open:
            properties["close"] = {"type": "array", "description": "Entries of open_findings that you are sure are settled",
                                   "items": {
                "type": "object", "required": ["id", "outcome", "reason", "evidence"], "properties": {
                    "id": text("Its id in open_findings"),
                    "outcome": {"type": "string", "enum": ["fixed", "not_a_bug"], "description":
                                "fixed if a later change stops the bug, not_a_bug if the finding was wrong"},
                    "reason": text("What convinced you, in one or two plain sentences for the thread", maxLength=REASON),
                    "evidence": schema("head"),
                }}}
        required = [*(["review", "checked"] if self.reviewing else []), *(["notes"] if self.remembers else [])]
        return Tool(self.finish, name="finish", description=(
            "Hand in the review when you are done looking and have made up your mind. "
            "Calling it again replaces what you give it."
        ), parameters={"type": "object", "required": required, "properties": properties})


def counted(finding, evidence):
    return [item for item in evidence if item["path"] == finding["path"] or not is_test(item["path"])]


def changed(finding, evidence):
    if finding.get("since") is None:
        return True
    gained, lost = edits(finding["since"])
    quoted = {squash(item["code"].strip().splitlines()[0])[:200] for item in counted(finding, evidence)}
    return finding.get("code") in lost or not quoted.isdisjoint(line[:200] for line in gained)
