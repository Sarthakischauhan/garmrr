import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from core_harness import Checkpoint

from garmrr.agent.addons.journal import Checkpoints


class JournalTests(unittest.IsolatedAsyncioTestCase):
    async def test_journal_writes_checkpoints(self):
        with TemporaryDirectory() as directory:
            await Checkpoints(directory).save_checkpoint(
                checkpoint=Checkpoint(session_id="run", turn=1, status="completed"))
            written = (Path(directory) / "run.checkpoints.jsonl").read_text()
            self.assertEqual(json.loads(written)["status"], "completed")
            with self.assertRaises(ValueError):
                Checkpoints(directory).path("../escape")
