"""The only way a finding gets out. Refusals tell the agent what to fix, and stay open until it does or withdraws the finding."""

import asyncio
import re

from core_harness import Tool

from garmrr.agent.models import evidence
from garmrr.agent.models.comment import LIMITS, comment, heading
from garmrr.agent.models.proof import SHOWN, Fix, Proof, describe, exit_code, script, verdict
from garmrr.agent.models.text import sanitize
from garmrr.agent.profiles import LEAD

OPTIONAL = {"side", "start_line", "suggestion", "test", "driven_by"}
REASON = 300


class Settled(ValueError):
    pass


class Prover:
    def __init__(self, shell):
        self.shell, self.proofs, self.lock = shell, {}, asyncio.Lock()

    async def run(self, script, fresh):
        try:
            return await self.shell(script, fresh=fresh)
        except TimeoutError as error:
            if str(error):
                raise
            return "exit=124"

    async def prove(self, command, path=None, content=None):
        if not isinstance(command, str) or not command.strip() or len(command) > 2000:
            raise ValueError("the command of a test must be 1 to 2000 characters")
        if (path is None) != (content is None):
            raise ValueError("a test needs path and content together")
        if path is not None and (path.startswith("/") or ".." in path.split("/") or len(content) > 20000):
            raise ValueError("the path of a test must stay in the repository and its content under 20000 characters")
        key = command, path, content
        if key in self.proofs:
            return self.proofs[key]
        async with self.lock:
            runs = {"head": [], "base": []}
            for n, revision in enumerate(("head", "base", "head", "base")):
                runs[revision].append(await self.run(script(revision, command, path, content or ""), fresh=n == 0))
                codes = [[exit_code(out) for out in runs[r]] for r in ("head", "base")]
                if n == 1 and not verdict(*codes)[0]:
                    break
        proven, reason = verdict(*codes)
        if not proven:
            raise ValueError(reason + "".join(f"\n\n{r} output:\n{runs[r][0][-SHOWN:].strip()}" for r in ("head", "base")))
        self.proofs[key] = Proof(describe(command, content), command, path, content)
        return self.proofs[key]

    async def fixes(self, proof, fix):
        if proof.path == fix.path:
            return None, ""
        async with self.lock:
            out = await self.run(script("head", proof.command, proof.path, proof.content or "", fix), fresh=True)
        code = exit_code(out)
        return (None, "") if code in (None, 124, 125, 137) else (code == 0, out[-SHOWN:].strip())


class Reporter:
    def __init__(self, anchors, cite, prover=None, prior=(), min_severity=None, found=None, answers=None):
        self.anchors, self.cite, self.prover, self.found = anchors, cite, prover, found
        self.known = {(p.get("path"), heading(p.get("body") or "")) for p in prior}
        self.min_severity, self.answers = min_severity, answers or {}
        self.comments, self.rejected = [], []
        self.ids, self.unsettled = {}, {}

    async def check(self, finding):
        test = finding.pop("test", None)
        if test is not None and self.prover is None:
            raise ValueError("there is no sandbox to run a test in. Leave test out and cite the code")
        if self.min_severity == "high" and finding.get("severity") != "high":
            raise Settled("this repository only wants high severity findings")
        await evidence.check(self.cite, finding.get("evidence"))
        result, proof = comment(finding, self.anchors), None
        if finding["happens"] not in ("ordinary", "rare"):
            raise ValueError("happens must be ordinary or rare")
        if finding["happens"] == "rare" and finding["severity"] == "high" and test is None:
            raise ValueError("a rare bug is medium unless a test reproduces it")
        name = finding["path"], heading(result["body"])
        if name in self.known:
            raise Settled("already reported")
        if test is not None:
            proof = await self.prover.prove(**{k: v for k, v in test.items() if v})
            result = comment(finding, self.anchors, proof.text)
        result["tested"] = await self.check_fix(finding, proof)
        result["profile"] = self.driver(finding)
        self.known.add(name)
        return result

    def driver(self, finding):
        profile = finding.get("driven_by")
        paths = "|".join(map(re.escape, {finding["path"], *(item["path"] for item in finding["evidence"])}))
        said = self.answers.get(profile, ()) if isinstance(profile, str) else ()
        return profile if any(re.search(rf"(?<![\w./-])(?:{paths})(?![\w/-]|\.\w)", answer) for answer in said) else None

    async def check_fix(self, finding, proof):
        if proof is None or finding.get("suggestion") is None:
            return False
        last = finding["line"]
        fix = Fix(finding["path"], finding.get("start_line") or last, last, finding["suggestion"])
        works, output = await self.prover.fixes(proof, fix)
        if works is False:
            raise ValueError("the test still fails with your suggestion applied. Correct it or leave it out."
                             f"\n\n{output}")
        return bool(works)

    async def report(self, **finding):
        finding = {k: v for k, v in finding.items() if v or k not in OPTIONAL}
        if isinstance(finding.get("test"), dict) and not any(finding["test"].values()):
            del finding["test"]
        try:
            result = await self.check(finding)
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            reason = str(error) if isinstance(error, ValueError) else f"malformed finding ({error})"
            entry = dict(path=finding.get("path"), line=finding.get("line"), title=finding.get("title"), reason=reason)
            self.rejected.append(entry)
            return f"refused: {reason}" + (self.close(finding) if isinstance(error, Settled) else self.keep(entry))
        self.comments.append(result)
        self.close(finding)
        if self.found:
            await self.found(result)
        if finding.get("driven_by", LEAD) != LEAD and not result["profile"]:
            return "accepted, but no answer from that profile names this code, so readers will not see driven_by"
        return "accepted"

    def keep(self, entry):
        if not all(isinstance(entry[k], str) and entry[k].strip() for k in ("path", "title")):
            return ""
        entry["title"] = sanitize(" ".join(entry["title"].split())[:LIMITS["title"]])
        id = self.ids.setdefault(self.name(entry), f"r{len(self.ids) + 1}")
        self.unsettled[id] = entry
        return f"\n\nThis stays open as {id} until you report it corrected or withdraw it in finish."

    def close(self, finding):
        self.unsettled.pop(self.ids.get(self.name(finding)), None)
        return ""

    def name(self, finding):
        return str(finding.get("path")), heading(sanitize(" ".join(str(finding.get("title")).split())))

    async def withdraw(self, item):
        id, reason = item.get("id"), item.get("reason")
        if id not in self.unsettled:
            return
        if not isinstance(reason, str) or not reason.strip() or len(reason) > REASON:
            raise ValueError(f"withdraw {id}: reason must be 1 to {REASON} characters")
        self.unsettled.pop(id)["withdrawn"] = reason.strip()

    def tool(self):
        text = lambda words, **more: {"type": "string", "description": words, **more}  # noqa: E731
        number = lambda words: {"type": "integer", "minimum": 1, "description": words}  # noqa: E731
        revision = {"type": "string", "enum": ["head", "base"]}
        test = {"test": {
            "type": "object", "required": ["command"], "description": (
                "A test that shows the bug. Leave it out if you have none. garmrr runs it on clean copies of base and the pull "
                "request, and refuses the finding "
                "unless it passes on base and fails here. Changes you made with bash are gone after that"),
            "properties": {
                "command": text("For example: python -m pytest -q test_proof.py"),
                "path": text("Repository-relative path of a test file to write first"),
                "content": text("Content of that file"),
            }}} if self.prover else {}
        driven_by = {"driven_by": {"type": "string", "enum": [LEAD, *self.answers], "description": (
            "Whose finding this is. Readers see it. Name the profile you asked if its answer raised this, or if this is what "
            f"that profile is there to judge and it agreed, even if you saw it first. {LEAD}: you would report it without any "
            "profile")}} if self.answers else {}
        return Tool(self.report, name="report", description=(
            "Report one bug introduced by this pull request. Refused, with the reason, if the line did not change, "
            "the evidence does not match the source, or a rare bug without a test is called high."
        ), parameters={
            "type": "object",
            "required": ["path", "line", "severity", "happens", "title", "explanation", "fix", "evidence", *driven_by],
            "properties": {
                "path": text("Changed file to comment on"),
                "line": number("Changed line, as numbered in the patches. Use 1 for a file without numbered lines"),
                "side": dict(revision, description="head for an added line (default), base for a removed line"),
                "start_line": number("First line of the range, in the same head hunk. Omit for one line"),
                "severity": {"type": "string", "enum": ["high", "medium"], "description": (
                    "high: loses or corrupts data, opens a security hole or breaks a main path. medium: everything else")},
                "happens": {"type": "string", "enum": ["ordinary", "rare"], "description": (
                    "ordinary: normal use reaches it. rare: it also takes a crash, a restart or unlucky timing")},
                "title": text("What breaks, in one short sentence", maxLength=LIMITS["title"]),
                "explanation": text("When it happens and what goes wrong, in one to three short sentences",
                                    maxLength=LIMITS["explanation"]),
                "fix": text("The smallest change that solves it, in one sentence", maxLength=LIMITS["fix"]),
                "suggestion": text("Code the author can apply with one click. Replaces every line from start_line to line, so "
                                   "include them all with their indentation"),
                **test,
                **driven_by,
                "evidence": evidence.schema("head", "base"),
            },
        })
