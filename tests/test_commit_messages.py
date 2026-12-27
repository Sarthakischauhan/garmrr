import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class CommitMessages(unittest.TestCase):
    def test_conventional_commit_subjects(self):
        script = Path(__file__).resolve().parents[1] / ".github/scripts/check_commit_message.py"
        cases = {
            "fix(memory): handle empty capture\n": True,
            "feat!: change the public API\n\nDetails.\n": True,
            "docs: explain setup\n": True,
            "Fix the memory bug\n": False,
            "fix: \n": False,
            "": False,
        }
        with tempfile.TemporaryDirectory() as directory:
            message = Path(directory) / "message"
            for text, valid in cases.items():
                with self.subTest(text=text):
                    message.write_text(text, encoding="utf-8")
                    result = subprocess.run([sys.executable, str(script), str(message)], capture_output=True)
                    self.assertEqual(result.returncode == 0, valid)
