"""What the agent hands in at the end: the text people read first, what it checked, labels, and earlier findings to close."""

from core_harness import Tool

from garmrr.agent.models.diff import edits, squash
from garmrr.agent.models.evidence import check, schema
from garmrr.agent.models.markdown import prose
from garmrr.agent.models.text import sanitize
from garmrr.agent.tools.files import is_test

SHORTEST, REVIEW, CHECK, REASON, ANSWER = 200, 800, 160, 300, 1000
MOST_LABELS, MOST_CHECKS = 3, 4


def room(rows):
    return min(REVIEW, SHORTEST + 4 * rows)


class Finish:
    def __init__(self, cite, labels=(), findings=(), asked=False, limit=REVIEW, reporter=None):
        self.cite, self.limit, self.reporter = cite, limit, reporter
        self.names = {item["name"].casefold(): item["name"] for item in labels}
        self.open = {f["id"]: f for f in findings}
        self.asked, self.answer = asked, None
        self.text, self.checked, self.labels, self.settled = None, [], [], []

    @property
    def review(self):
        listed = "\n".join(["**Checked**\n", *(f"- {line}" for line in self.checked)]) if self.checked else None
        return "\n\n".join(filter(None, [self.text, listed])) or None

    @property
    def done(self):
        return bool(self.text and self.checked)

    async def finish(self, review=None, checked=None, labels=None, close=None, answer=None, withdraw=None):
        wrong = []
        for part in (self.write(review), self.cover(checked), self.respond(answer), self.label(labels),
                     *map(self.settle, close or ()), self.drop(withdraw)):
            try:
                await part
            except (ValueError, TypeError, AttributeError) as error:
                wrong.append(str(error))
        return f"refused: {'; '.join(wrong)}. Everything else is saved" if wrong else "accepted"

    async def write(self, review):
        if review is None and self.text:
            return
        self.text = prose(review, self.limit)

    async def cover(self, checked):
        if checked is None and self.checked:
            return
        if not isinstance(checked, list) or not 1 <= len(checked) <= MOST_CHECKS or not all(isinstance(c, str) for c in checked):
            raise ValueError(f"checked: list 1 to {MOST_CHECKS} things you checked and what you found")
        try:
            self.checked = [prose(" ".join(line.split()), CHECK) for line in checked]
        except ValueError as error:
            raise ValueError(f"checked: {error} for each") from None

    async def drop(self, withdraw):
        if self.reporter is None:
            return
        for item in withdraw or ():
            await self.reporter.withdraw(item)
        if left := [f"{id} ({e['path']}: {e['title']})" for id, e in self.reporter.unsettled.items()]:
            raise ValueError(f"refused findings are still open: {', '.join(left)}. If you still think it is a bug, report it "
                             "corrected, without a test if none can show it. Else withdraw it and say what disproved it")

    async def respond(self, answer):
        if not self.asked or answer is None and self.answer:
            return
        try:
            self.answer = prose(answer, ANSWER)
        except ValueError as error:
            raise ValueError(f"answer: {error}. Someone is waiting for a reply to focus") from None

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
            if outcome == "not_a_bug" and finding.get("proven"):
                raise ValueError("a test reproduced this bug, so it was one")
            if outcome == "fixed" and not changed(finding, evidence):
                raise ValueError("nothing you quoted changed since the finding, and a new test fixes nothing. Quote a whole line "
                                 "of the change that fixes it. If the code was right all along, the outcome is not_a_bug. If "
                                 "only its indentation changed, leave the finding open")
        except ValueError as error:
            raise ValueError(f"{id}: {error}") from None
        self.settled.append(dict(id=id, outcome=outcome, reason=sanitize(reason.strip()), evidence=counted(finding, evidence)))

    def tool(self):
        text = lambda words, **more: {"type": "string", "description": words, **more}  # noqa: E731
        properties = {
            "review": text("What the reader sees first, in the form that suits this pull request. Lists, tables, quotes and code "
                           "blocks work. Links, mentions, images, HTML and diagrams do not", maxLength=self.limit),
            "checked": {"type": "array", "minItems": 1, "maxItems": MOST_CHECKS, "description": (
                "What you checked and what you found, listed under review. Most important first"),
                "items": text("One short line, such as: Two saves at once in `store.py`: the lock covers both", maxLength=CHECK)},
        }
        if self.reporter is not None:
            properties["withdraw"] = {"type": "array", "description": "Refused findings that are not bugs after all", "items": {
                "type": "object", "required": ["id", "reason"], "properties": {
                    "id": text("The id that report gave it, such as r1"),
                    "reason": text("What disproved it", maxLength=REASON)}}}
        if self.asked:
            properties["answer"] = text("Your reply to the person who wrote focus, posted as a comment of its own. Same rules",
                                        maxLength=ANSWER)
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
        return Tool(self.finish, name="finish", description=(
            "Hand in the review when you are done looking. Findings go through report, not here. "
            "Calling it again replaces what you give it."
        ), parameters={"type": "object", "required": ["review", "checked", *(["answer"] if self.asked else [])],
                       "properties": properties})


def counted(finding, evidence):
    return [item for item in evidence if item["path"] == finding["path"] or not is_test(item["path"])]


def changed(finding, evidence):
    if finding.get("since") is None:
        return True
    gained, lost = edits(finding["since"])
    quoted = {squash(item["code"].strip().splitlines()[0])[:200] for item in counted(finding, evidence)}
    return finding.get("code") in lost or not quoted.isdisjoint(line[:200] for line in gained)
