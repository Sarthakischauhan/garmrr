import json
import re
import subprocess
import unittest
from pathlib import Path

from garmrr.agent.models.comment import heading, rank
from garmrr.server.models import presentation
from garmrr.server.models.commands import TRICKS, commands

BODY = "**Fails when `a|b` is empty**\n\nIt breaks.\n\nCheck it."
BUG = dict(path="a|b.py", line=3, side="RIGHT", severity="high", proven=True, tested=True, body=BODY, profile=None)


class PresentationTests(unittest.TestCase):
    def test_chips_do_not_change_what_a_finding_is(self):
        posted = presentation.inline(BUG)
        self.assertEqual(set(posted), {"path", "line", "side", "body"})
        self.assertEqual(re.findall(r'alt="(.*?)"', posted["body"].split("\n\n")[1]), ["High", "Reproduced", "Fix tested"])
        self.assertEqual(heading(posted["body"]), heading(BODY))
        self.assertEqual(presentation.plain(posted["body"]), BODY)
        self.assertEqual(presentation.plain(None), "")
        self.assertEqual(presentation.plain("Says **High** · here"), "Says **High** · here")

    def test_the_review_queue_reads_what_garmrr_writes(self):
        about = dict(review="Adds a cache.", details=["Covers `abc`"])
        comments = [presentation.inline(dict(BUG, profile="product", model="vercel:openai/gpt-5.4-mini"), edge)["body"]
                    for edge in (None, "https://edge.example")]
        overviews = [presentation.overview("<!-- garmrr:abc123:0 -->", verdict, found, reviewed=1, **about)
                     for verdict, found in (("safe", []), ("call", [BUG]), ("block", [BUG, BUG]), ("unsure", []))]
        script = """
            import {finding, overview} from "./src/worker/api/findings.mjs";
            const {comments, overviews} = JSON.parse(process.argv[1]), by = body => ({author: {login: "garmrr"}, body});
            console.log(JSON.stringify([comments.map(b => finding(by(b), "garmrr")), overviews.map(b => overview([by(b)], "garmrr"))]))"""
        done = subprocess.run(["node", "--input-type=module", "-e", script, json.dumps(dict(comments=comments, overviews=overviews))],
                              cwd=Path(__file__).parents[2], capture_output=True, text=True, check=True)
        findings, seen = json.loads(done.stdout)
        for finding, model in zip(findings, ("gpt-5.4-mini via vercel", "gpt-5.4-mini")):
            self.assertEqual(finding, dict(title="Fails when `a|b` is empty", severity="high", reproduced=True, tested=True,
                                           profile="product", model=model))
        self.assertEqual([o["verdict"] for o in seen], ["safe", "call", "block", "unsure"])
        self.assertEqual({(o["sha"], o["about"]) for o in seen}, {("abc123", "Adds a cache.")})

    def test_every_chip_has_its_image(self):
        folder = Path(__file__).parents[2] / "assets/chips"
        self.assertEqual({p.stem for p in folder.iterdir()}, set(presentation.LABELS))

    def test_findings_from_before_the_chips_still_count(self):
        old = ("**Slow**\n\n**Medium** · 🎾 Reproduced\n\nIt waits.\n\n"
               '<sub>Sniffed out by <img src="https://models.dev/logos/openai.svg"> gpt-5.4-mini</sub>')
        self.assertEqual(presentation.posted("a.py", 1, old), dict(
            path="a.py", line=1, body="**Slow**\n\nIt waits.", severity="medium", proven=True, tested=False, profile=None))

    def test_a_finding_names_its_model_without_changing_what_it_is(self):
        for model, path, text in (
            ("openai:gpt-6.1-terra", "openai/gpt-6.1-terra", ""),
            ("gemini:gemini-3.8-flash", "google/gemini-3.8-flash", ""),
            ("vercel:openai/gpt-5.4-mini", "openai/gpt-5.4-mini", " via vercel"),
            ("openrouter:deepseek/new-model", "deepseek/new-model", " via openrouter"),
            ("ollama:qwen:8b", "ollama/qwen:8b", ""),
            ("ollama:qwen<3>", None, "qwen&lt;3&gt;"),
        ):
            for edge in (None, "https://edge.example"):
                with self.subTest(model, edge=edge):
                    body = presentation.inline(dict(BUG, model=model), edge)["body"]
                    row = body.split("\n\n")[1]
                    if edge and path:
                        name = path.partition("/")[2]
                        self.assertTrue(row.endswith(f'<img src="{edge}/chips/{path}.svg" alt="{name}" height="20">{text}'))
                    else:
                        self.assertTrue(row.endswith((path or "").partition("/")[2] + text + "</kbd>"))
                    self.assertEqual(presentation.plain(body), BODY)
                    self.assertEqual(presentation.posted("a|b.py", 3, body), {k: v for k, v in BUG.items() if k != "side"})

    def test_a_finding_names_the_profile_that_drove_it(self):
        bug = dict(BUG, profile="product", model="grok:grok-4.7")
        for edge, chip in (
            (None, "<kbd>product profile</kbd>"),
            ("https://edge.example", '<img src="https://edge.example/chips/profile/product.svg" alt="product profile" height="20">'),
        ):
            with self.subTest(edge=edge):
                body = presentation.inline(bug, edge)["body"]
                self.assertIn(chip, body.split("\n\n")[1])
                self.assertEqual(presentation.plain(body), BODY)
                self.assertEqual(presentation.posted("a|b.py", 3, body)["profile"], "product")
        self.assertIn("is empty<br><sub>product profile</sub> |", presentation.table([bug]))
        self.assertNotIn("profile", presentation.table([BUG]))
        shown = presentation.overview("", "block", [bug], "x", [])
        self.assertEqual(presentation.recounted(shown, "block", [bug]), shown)
        quoting = presentation.inline(dict(BUG, body='**Bad**\n\nSet alt="x profile".'))["body"]
        self.assertIsNone(presentation.posted("a.py", 1, quoting)["profile"])

    def test_the_details_name_who_was_asked(self):
        self.assertIsNone(presentation.asked([], [BUG]))
        self.assertEqual(presentation.asked(["product", "skeptic", "product"], [BUG, dict(BUG, profile="product")]),
                         "The reviewer asked `product` (drove 1 finding), `skeptic`")

    def test_overview(self):
        def show(verdict, findings=(), **more):
            return presentation.overview("<!-- m -->", verdict, findings, "Adds x.\n\n| a |", ["2 files"], **dict(dict(reviewed=2), **more))

        text = show("block", [BUG], model="openai:m1")
        self.assertTrue(text.startswith("<!-- m -->\n## 🐾 1 open bug to fix before merging\n\n<!-- garmrr-about -->\nAdds x."))
        self.assertEqual(presentation.about(text), "Adds x.\n\n| a |")
        self.assertIsNone(presentation.about("<!-- garmrr:abc:0 -->\n## Older layout"))
        self.assertIn(r"| Fails when `a\|b` is empty | `a\|b.py:3` |", text)
        self.assertNotIn("Reproduced", text)
        shown, folded = text.split("<details>")
        for detail in ("2 files", "To settle one", "👍", "m1</kbd></summary>"):
            self.assertNotIn(detail, shown)
            self.assertIn(detail, folded)
        self.assertNotIn("👍", show("safe"))
        for verdict, findings, more, line in (
            ("safe", [], {}, "All clear, safe to merge"), ("call", [BUG, BUG], {}, "2 open bugs, your call"),
            ("unsure", [], {}, "No bugs found, but some of this went unchecked"),
            ("unsure", [], dict(known=False), "No new bugs found, but some of this went unchecked"),
            ("unsure", [BUG], {}, "1 open bug, but some of this went unchecked"),
            ("unsure", [], dict(reviewed=0), "Nothing to sniff here"),
        ):
            self.assertIn(f"## 🐾 {line}\n", show(verdict, findings, **more))

    def test_a_finding_reads_back_as_it_was_posted(self):
        body = presentation.inline(BUG)["body"]
        self.assertEqual(presentation.posted("a|b.py", 3, body), {k: v for k, v in BUG.items() if k != "side"})

    def test_tricks_are_commands(self):
        def said(word):
            return commands([dict(id=5, body="/garmrr " + word, author_association="OWNER")])

        for trick, command in TRICKS.items():
            self.assertEqual(said(trick), said(command))
            self.assertIn(f"| `/garmrr {command}` | `/garmrr {trick}` |", presentation.HELP)

    def test_structured_severity_wins(self):
        medium = dict(severity="medium", body="**High** retry count", proven=True)
        high = dict(severity="high", body="Lost payment")
        self.assertEqual(rank([medium, high]), [high, medium])


if __name__ == "__main__":
    unittest.main()
