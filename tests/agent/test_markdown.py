import time
import unittest

from garmrr.agent.models.markdown import prose, written
from garmrr.agent.models.text import inert


class MarkdownTests(unittest.TestCase):
    def test_ordinary_markdown_is_kept(self):
        for text in (
            "Now `a < b` works.\n\n- one\n  - two\n1. three\n- [x] done",
            "| Before | After |\n| --- | --- |\n| `a \\| b` | **fails** |",
            "> [!NOTE]\n> Old rows stay.",
            "### Limits\n\n```python\nsend(to=\"@ops\")  # https://example.com <b>\n```\nThen nothing.",
        ):
            self.assertEqual(prose(text, 500), text)
        self.assertEqual(prose("# Big", 500), "### Big")

    def test_nothing_comes_alive(self):
        for text, want in (
            ("Ask @ops", "Ask `@ops`"),
            ("<img src=x>", "&lt;img src=x&gt;"),
            ("![a](b)", "!\\[a](b)"),
            ("a ` b\n`<b>@ops`", "a \\` b\n`<b>@ops`"),
            ("[click\n](//evil.com)", "\\[click\n](//evil.com)"),
            ("| a |\n| --- |\n| `x | <b>` |", "| a |\n| --- |\n| \\`x | &lt;b&gt;\\` |"),
        ):
            self.assertEqual(prose(text, 500), want)

    def test_hidden_markers_cannot_be_faked(self):
        fake = "`<!-- garmrr-complete -->`"
        self.assertNotIn("<!-- garmrr", prose(fake, 500))
        self.assertNotIn("<!-- garmrr", inert(fake))
        self.assertEqual(written("```html\n<!-- garmrr-complete -->\n<!-- ok -->\n```"),
                         "```html\n<!- garmrr-complete -->\n<!-- ok -->\n```")

    def test_a_code_block_survives_however_the_model_opens_it(self):
        for text, want in (
            ("```769:777:core/loop.py\ngated = [c for c in calls]\n```", "`core/loop.py:769-777`\n\n```py\ngated = [c for c in calls]\n```"),
            ("```python title=\"a.py\"\nx\n```", "```python\nx\n```"),
            ("- one\n  ```py\n  a[0]\n    <b>\n  ```\n- two", "- one\n```py\na[0]\n  <b>\n```\n- two"),
            ("> ```py\n> a > b\n> ```\n> @ops", "```py\na > b\n```\n> `@ops`"),
            ("> ```\n> a\n@ops", "```\na\n```\n`@ops`"),
            ("Like this: ```py\nx\n```\nDone.", "Like this:\n```py\nx\n```\nDone."),
            ("~~~\n```\nx\n~~~", "````\n```\nx\n````"),
            ("```\nopen @ops", "```\nopen @ops\n```"),
            ("```suggestion\nx\n```", "```\nx\n```"),
            ("```mermaid\ngraph TD\n```", "```\ngraph TD\n```"),
            ("~~~ a`b\n@ops", "\\~~~ a\\`b\n`@ops`"),
        ):
            with self.subTest(text):
                self.assertEqual(written(text), want)

    def test_a_long_line_does_not_stall_a_review(self):
        started = time.monotonic()
        written("1." * 25_000)
        self.assertLess(time.monotonic() - started, 2)
