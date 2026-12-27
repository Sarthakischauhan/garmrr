"""The watch script of the garmrr-reviews skill understands what garmrr really posts."""

import importlib.util
import unittest
from pathlib import Path

from garmrr.server.models import presentation, verdict

SCRIPT = Path(__file__).parents[1] / ".agents/skills/garmrr-reviews/scripts/watch.py"
spec = importlib.util.spec_from_file_location("watch", SCRIPT)
watch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(watch)

HEAD, OLD = "a" * 40, "b" * 40
FINDING = dict(path="cart.py", line=2, side="RIGHT", severity="medium", body="**Empty carts crash**\n\nmean() gets no items.")


def said(body, at=5, by="garmrr", id=1, role="NONE"):
    return dict(databaseId=id, body=body, url=f"https://github.com/c{id}", createdAt=f"2026-01-01T00:00:0{at}Z",
                authorAssociation=role, author={"login": by})


def overview(sha=HEAD, request=0, decision="safe", findings=(), known=True):
    marker = f"<!-- garmrr:{sha}:{request} -->" + verdict.COMPLETE * (decision == "safe")
    return presentation.overview(marker, decision, list(findings), "Adds a cart.", ["Covers it"], "grok:grok-4.7", 1, known)


def thread(by="garmrr", resolved=False):
    first = dict(body=presentation.inline(FINDING)["body"], url="https://github.com/r1", author={"login": by})
    return dict(isResolved=resolved, path="cart.py", line=2, comments={"nodes": [first]})


def look(*comments, threads=(), reviews=(), **fields):
    pr = dict(state="OPEN", isDraft=False, headRefOid=HEAD, comments={"nodes": comments}, reviews={"nodes": reviews},
              commits={"nodes": [{"commit": {"committedDate": "2026-01-01T00:00:01Z"}}]}, reviewThreads={"nodes": threads})
    return watch.look(dict(pr, **fields))


class Watching(unittest.TestCase):
    def test_a_clear_verdict_on_the_newest_commit_ends_the_wait(self):
        seen = look(said(overview()), threads=[thread(resolved=True)])
        self.assertEqual((seen["code"], seen["bugs"]), (0, {}))
        self.assertIn("All clear, safe to merge", seen["text"])
        self.assertNotIn("Approved on GitHub", seen["text"])
        self.assertNotIn("<!--", seen["text"])
        approval = dict(state="APPROVED", author={"login": "garmrr"}, commit={"oid": HEAD})
        self.assertIn("Approved on GitHub", look(said(overview()), reviews=[approval])["text"])

    def test_every_other_verdict_needs_action(self):
        for decision in ("call", "block", "unsure"):
            findings = [] if decision == "unsure" else [FINDING]
            seen = look(said(overview(decision=decision, findings=findings)), threads=[thread()] * len(findings))
            self.assertEqual(seen["code"], 1, decision)
        self.assertEqual(look(said(overview()), threads=[thread()])["code"], 1)

    def test_it_waits_while_a_review_is_missing_running_or_out_of_date(self):
        self.assertIsNone(look()["code"])
        self.assertIsNone(look(said(overview(sha=OLD)))["code"])
        seen = look(said(presentation.started(HEAD, overview(), [FINDING])), threads=[thread()])
        self.assertEqual((seen["code"], seen["running"]), (None, True))
        self.assertEqual(seen["bugs"]["https://github.com/r1"], ("cart.py:2", "**Empty carts crash**\n\nmean() gets no items."))
        self.assertFalse(look(said(presentation.started(OLD, "")))["running"])

    def test_a_new_command_makes_the_last_verdict_out_of_date(self):
        ask = dict(by="ann", id=9, role="OWNER")
        self.assertIsNone(look(said(overview()), said("/garmrr full", **ask))["code"])
        self.assertEqual(look(said(overview(request=9)), said("/garmrr full", **ask))["code"], 0)
        for ignored in (said("/garmrr pause", **ask), said("/garmrr", by="eve", id=9)):
            self.assertEqual(look(said(overview()), ignored)["code"], 0)

    def test_it_stops_when_no_review_will_come(self):
        failed = "<!-- garmrr-failed:d1 -->\n" + presentation.failure("review", "quota")
        seen = look(said(failed))
        self.assertEqual(seen["code"], 2)
        self.assertIn("out of quota", seen["text"])
        self.assertIsNone(look(said(failed, at=0))["code"])
        self.assertIsNone(look(said("<!-- garmrr-failed:d1 -->\n" + presentation.failure("question", "")))["code"])
        self.assertEqual((look(isDraft=True)["code"], look(state="MERGED")["code"]), (2, 2))

    def test_only_the_app_is_believed(self):
        seen = look(said(overview(), by="eve"), threads=[thread(by="eve")])
        self.assertEqual((seen["code"], seen["bugs"]), (None, {}))
