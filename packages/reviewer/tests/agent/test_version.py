import json
import tempfile
import unittest
from pathlib import Path

from evals import grade
from evals.compare import compare
from evals.replay import pins
from garmrr.agent import VERSION, version


class Version(unittest.TestCase):
    def test_it_names_the_version_and_the_files(self):
        self.assertRegex(VERSION, r"^\d+\.\d+\.\d+$")
        self.assertRegex(version.harness()["agent"], rf"^{VERSION}\+[0-9a-f]{{8}}$")
        self.assertEqual(set(version.harness()), {"agent", "symphony-core", "symphony-harness"})

    def test_any_file_of_the_agent_changes_it_but_a_readme_does_not(self):
        with tempfile.TemporaryDirectory() as root:
            folder = Path(root)
            for name in ("agent.py", "prompts/review.md", "profiles/scout.yaml", "README.md"):
                (folder / name).parent.mkdir(exist_ok=True)
                (folder / name).write_text("old")
            seen = {version.fingerprint(folder)}
            for name in ("agent.py", "prompts/review.md", "profiles/scout.yaml"):
                (folder / name).write_text("new")
                seen.add(version.fingerprint(folder))
            self.assertEqual(len(seen), 4)
            (folder / "README.md").write_text("new")
            (folder / "agent.pyc").write_text("new")
            self.assertIn(version.fingerprint(folder), seen)

    def test_comparing_two_reports_names_both_agents(self):
        class Args:
            split = model = mode = cassette_mode = "x"
            price_in = price_out = 1.0

        empty = dict.fromkeys(("reviewed", "defects", "found", "findings", "unadjudicated", "errors"), 0)

        overall = {**{key: None for key, _, _ in grade.COLUMNS}, **empty}
        new = dict(pins=pins(Args, [], "s"), cases=[], metrics=dict(overall=overall, by_source={}))
        old = json.loads(json.dumps(new))
        old["pins"]["harness"]["agent"] = "0.0.0+00000000"
        self.assertIn(f'agent: "0.0.0+00000000" -> "{version.agent_version()}"', compare(old, new))
        del old["pins"]["harness"]
        self.assertIn(f'agent: null -> "{version.agent_version()}"', compare(old, new))
