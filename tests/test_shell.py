import subprocess
import unittest

from garmrr.sandbox.shell import bounded


def run(command, seconds=5):
    return subprocess.run(bounded(command, seconds), capture_output=True, text=True, check=True).stdout


class Shell(unittest.TestCase):
    def test_noisy_commands_keep_exit_code_and_summary(self):
        for code in (0, 3):
            out = run(f"seq 1 50000; echo 'SUMMARY done'; exit {code}")
            self.assertTrue(out.endswith(f"SUMMARY done\n\nexit={code}\n"), out[-60:])
            self.assertTrue(out.startswith("1\n2\n"))
            self.assertIn("\n[the middle of the output is left out]\n", out)
            self.assertLess(len(out), 30100)
        self.assertEqual(run("seq 1 3"), "1\n2\n3\n\nexit=0\n")

    def test_quoting_stderr_and_timeout(self):
        self.assertEqual(run("printf '%s' \"it's\" >&2"), "it's\nexit=0\n")
        self.assertEqual(run("sleep 5", 1), "\nexit=124\n")
