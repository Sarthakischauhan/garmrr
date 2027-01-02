import asyncio
import os
import sqlite3
import tempfile
import unittest
from contextlib import nullcontext
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from garmrr.agent.models.profile import parse
from garmrr.server.repositories.reviews import Reviews
from garmrr.server.services import events
from tests.fixtures import files, played, pr

BEAVER = "face: 🦫\nwakes: [merged]\ntools: [bash]\ninstructions: Keep the docs true.\n"
MERGED = dict(pr, state="closed", merged=True, body="Renames a flag")


class Pull:
    api, root, repo, number, path = None, "/repos/o/r", "o/r", 7, "/repos/o/r/pulls/7"

    def __init__(self, profiles, comments=()):
        self.profiles, self.comments, self.asked = profiles, [*comments], []

    def profile_paths(self, sha):
        self.asked.append(sha)
        return [PurePosixPath(name + ".yaml") for name in self.profiles]

    def text(self, sha, path):
        return self.profiles.get(PurePosixPath(path).stem)

    def conversation(self):
        return self.comments

    def files(self, base, head):
        return files

    def commits(self):
        return ["feat: rename"]

    def comment(self, body):
        self.comments.append(dict(id=len(self.comments) + 1, body=body, user=dict(login="garmrr[bot]", type="Bot")))

    def edit_comment(self, comment_id, body):
        next(c for c in self.comments if c["id"] == comment_id)["body"] = body


class EventTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, BOT_LOGIN="garmrr[bot]", SESSION_DIR=str(Path(folder)), REVIEW_MODEL="m:x"))
        self.enterContext(patch.object(events, "load_config", lambda *_: {}))
        self.store, self.runs = Reviews(sqlite3.connect(":memory:")), []

    def wake(self, pull, say="Fix `a.md:3`.", publish=True):
        async def play(model, system, data, tools, limits):
            self.runs.append(dict(system=system, data=data, tools=[t.name for t in tools], limits=limits))
            if say:
                self.assertEqual(await next(t for t in tools if t.name == "say").execute(sink=None, args=dict(text=say)), "accepted")
            return dict(output_text="Done.", usage={})

        with played(play):
            asyncio.run(events.wake(pull, self.store, MERGED, "merged", publish, nullcontext))

    def test_an_agent_wakes_says_one_thing_and_is_not_woken_twice(self):
        pull = Pull(dict(docs=BEAVER))
        self.wake(pull)
        self.wake(pull)
        (run,), (comment,) = self.runs, pull.comments
        self.assertTrue(run["system"].startswith("Keep the docs true."))
        self.assertEqual((run["tools"], run["data"]["event"], run["data"]["commits"]), (["read_diff", "say"], "merged", ["feat: rename"]))
        self.assertEqual((run["limits"]["max_turns"], run["limits"]["max_runtime_seconds"]), (20, 300))
        self.assertEqual(comment["body"], "<!-- garmrr-agent:docs -->\n### 🦫 docs\n\nFix `a.md:3`.\n\n"
                                          "<sub>Woke up because this was merged</sub>")
        self.assertEqual(set(pull.asked), {"base"})

    def test_silence_posts_nothing_and_costs_no_second_run(self):
        pull = Pull(dict(docs=BEAVER))
        self.wake(pull, say=None)
        self.wake(pull)
        self.assertEqual((len(self.runs), pull.comments), (1, []))

    def test_a_host_that_lost_its_disk_edits_its_old_comment(self):
        pull = Pull(dict(docs=BEAVER))
        self.wake(pull)
        self.store = Reviews(sqlite3.connect(":memory:"))
        self.wake(pull, say="Fix `b.md:1`.")
        self.assertEqual(len(pull.comments), 1)
        self.assertIn("b.md", pull.comments[0]["body"])

    def test_nothing_runs_unless_the_repository_asks_for_it(self):
        self.wake(Pull({}))
        self.wake(Pull(dict(sql="instructions: Check migrations.")))
        self.wake(Pull(dict(docs=BEAVER), [dict(id=1, body="/garmrr pause", author_association="OWNER", user=dict(login="dev"))]))
        self.assertEqual(self.runs, [])

    def test_only_a_few_agents_wake_for_one_event(self):
        self.wake(Pull({name: BEAVER for name in "edcba"}), publish=False)
        self.assertEqual(len(self.runs), 3)

    def test_mistakes_are_named(self):
        for more, reason in (("wakes: [lunch]", "may only name merged"), ("wakes: merged", "list of names"), ("face: <b>", "emoji")):
            with self.assertRaisesRegex(ValueError, reason):
                parse("a", "instructions: x\n" + more)


if __name__ == "__main__":
    unittest.main()
