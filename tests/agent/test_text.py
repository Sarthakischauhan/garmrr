import os
import unittest
from unittest.mock import patch

from garmrr.agent.models.comment import comment, summarize
from garmrr.agent.models.text import inert, redact


class Redact(unittest.TestCase):
    def test_ordinary_words_and_code_are_not_secrets(self):
        for text in ("the disk-snapshot-cleanup-v2 job never runs", "risk-assessment-service-2 drops errors",
                     "api_key=os.environ is read before load", "password = request.form is logged",
                     "access_token = get_token2() can be None", "password: required when SSO is off"):
            self.assertEqual(redact(text), text)

    def test_credentials_are_masked(self):
        for value in ("sk-" + "proj-a1B2c3D4e5F6g7H8i9J0", "gh" + "s_" + "a1B2" * 9, "AKIA" + "A1B2C3D4E5F6G7H8",
                      "-----BEGIN RSA " + "PRIVATE KEY-----\nabc\n-----END RSA PRIVATE KEY-----"):
            self.assertEqual(redact(f"Uses {value} here"), "Uses REDACTED here")
        self.assertEqual(redact("password = 'correcthorse'"), "password = 'REDACTED'")
        self.assertEqual(redact("DB_PASSWORD=hunter2hunter2"), "DB_PASSWORD=REDACTED")
        with patch.dict(os.environ, SPRITES_TOKEN="plain words no pattern", APP_PRIVATE_KEY_PATH="/run/app.pem"):
            self.assertEqual(redact("got plain words no pattern from /run/app.pem"), "got REDACTED from /run/app.pem")

    def test_finding_with_a_secret_is_masked_and_still_published(self):
        finding = dict(path="a.py", line=1, severity="high", title="Hardcoded password", fix="Read it from the vault",
                       explanation="password = 'correcthorse' ships to clients")
        anchors = {("a.py", 1, "RIGHT"): 1}
        self.assertIn("password = 'REDACTED' ships to clients", comment(finding, anchors)["body"])
        with self.assertRaisesRegex(ValueError, "credentials"):
            comment(dict(finding, suggestion="password = 'correcthorse'"), anchors)
        self.assertEqual(summarize("Adds password = 'correcthorse'"), "Adds password = 'REDACTED'")


class Inert(unittest.TestCase):
    def test_ordinary_text_is_unchanged(self):
        for text in ("Reads config[0] & returns `a_b`", "One.\n\n- two\n- `three", r"C:\temp and a|b"):
            self.assertEqual(inert(text), text)

    def test_code_stays_readable(self):
        for text, want in {
            "The @property getter runs twice.": "The `@property` getter runs twice.",
            "Uses `@cache` when a < b": "Uses `@cache` when a &lt; b",
            "Returns List<T> not `List<T>`": "Returns List&lt;T&gt; not `List<T>`",
            "**Drops the @wraps**\n\nSee https://x.test/a?b=1.": "**Drops the `@wraps`**\n\nSee `https://x.test/a?b=1`.",
        }.items():
            self.assertEqual(inert(text), want)

    def test_markup_cannot_be_smuggled(self):
        for text, want in {
            "[click](https://x.test)": r"\[click](`https://x.test`)",
            "[click](/settings)": r"\[click](/settings)",
            "&#64;admin": "&amp;#64;admin",
            r"\`x` @a": r"\\`x` `@a`",
            "a ` b\n` @a ` c": r"a ` b ` `@a` \` c",
            "a `b\n\n@a` c": r"a \`b" + "\n\n" + r"`@a`\` c",
            "`a`@b`c`": "`a` `@b` `c`",
            r"@a\```<b>```": r"`@a`\\```<b>```",
            r"`a\`@b": r"`a\` `@b`",
        }.items():
            self.assertEqual(inert(text), want)

    def test_findings_and_summaries_are_posted(self):
        finding = dict(path="a.py", line=1, severity="high", title="Fails when a < b", explanation="Seen in @run",
                       fix="Use <=", suggestion="if a <= b:  # @x")
        self.assertEqual(
            comment(finding, {("a.py", 1, "RIGHT"): 1})["body"],
            "**Fails when a &lt; b**\n\nSeen in `@run`\n\n```suggestion\nif a <= b:  # @x\n```")
        self.assertEqual(summarize("Adds @cache"), "Adds `@cache`")
        self.assertEqual(summarize(None), "Summary unavailable.")

    def test_code_in_a_finding_keeps_its_lines(self):
        block = "Crashes for an empty cart.\n\n```python\nif a < b:\n    total([])  # @x\n```"
        finding = dict(path="a.py", line=1, severity="high", title="Crashes", explanation=block)
        self.assertEqual(comment(finding, {("a.py", 1, "RIGHT"): 1})["body"], f"**Crashes**\n\n{block}")
