import unittest
from pathlib import Path
from types import SimpleNamespace

from garmrr.agent.models.profile import Profile
from garmrr.agent.models.skill import Skill, parse
from garmrr.agent.skills import BUNDLED
from garmrr.server.services import skills

GOOD = "---\nname: audit\ndescription: >\n  How to\n  audit\nlicense: MIT\n---\n\n# Audit\n\n---\nFollow the input.\n"


class SkillTests(unittest.TestCase):
    def test_a_skill_from_elsewhere_works_as_it_is(self):
        self.assertEqual(parse("audit", GOOD.replace("\n", "\r\n"), "x"), Skill("audit", "How to audit", "# Audit\n\n---\nFollow the input.", "x"))

    def test_mistakes_are_named(self):
        for text, reason in (("# Audit", "between two ---"), ("---\na: [\n---\nx", "not valid YAML"), ("---\nname: audit\n---\nx", "no description"),
                             ("---\n- x\n---\nx", "no description"), ("---\nname: b\ndescription: x\n---\nx", "match its folder"),
                             ("---\ndescription: x\n---\n \n", "1 to 30000"), ("---\ndescription: x\n---", "1 to 30000"),
                             ("---\ndescription: x\n---\n" + "x" * 30_001, "1 to 30000")):
            with self.subTest(reason), self.assertRaisesRegex(ValueError, reason):
                parse("audit", text)

    def test_only_the_skills_that_profiles_name_come_from_the_base_branch(self):
        files = {".agents/skills/audit/SKILL.md": GOOD, ".agents/skills/broken/SKILL.md": "# Broken"}
        asked = []

        def text(sha, path):
            asked.append((sha, path))
            return files.get(path)

        named = [Profile("a", "x", "", skills=("audit", "gone")), Profile("b", "x", "", skills=("audit", "broken", "security-audit"))]
        found, warnings = skills.load(SimpleNamespace(text=text), "base", named)
        self.assertEqual(set(found), {*BUNDLED, "audit"})
        self.assertEqual(found["audit"].folder, ".agents/skills/audit")
        self.assertEqual(asked, [("base", f".agents/skills/{name}/SKILL.md") for name in ("audit", "broken", "gone", "security-audit")])
        self.assertEqual(warnings, ["Ignored the skill `broken`: it must start with a name and a description between two --- lines",
                                    "Ignored the skill `gone`: there is no .agents/skills/gone/SKILL.md on the base branch"])

    def test_a_review_reads_a_limited_number(self):
        named = [Profile(p, "x", "", skills=tuple(f"{p}{n}" for n in range(10))) for p in "abc"]
        found, warnings = skills.load(SimpleNamespace(text=lambda sha, path: "---\ndescription: x\n---\nx"), "base", named)
        self.assertEqual(len(found), len(BUNDLED) + 20)
        self.assertEqual(warnings, ["Ignored 10 of 30 skills: only the first 20 by name are read"])

    def test_this_repository_has_no_broken_skills(self):
        for path in Path(".agents/skills").glob("*/SKILL.md"):
            parse(path.parent.name, path.read_text())


if __name__ == "__main__":
    unittest.main()
