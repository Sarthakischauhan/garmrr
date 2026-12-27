"""What GitHub answers, shared by the tests."""

import base64
import json
from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

from core_ai import ModelRegistry

files = [{"filename": "a.py", "changes": 2, "patch": "@@ -4,2 +4,2 @@\n x\n-y\n+z"}]
finding = {"path": "a.py", "line": 5, "body": "Invalid return", "severity": "high"}
pr = {
    "base": {"sha": "base"},
    "title": "test",
    "draft": False,
    "author_association": "OWNER",
    "state": "open",
    "head": {"sha": "abc"},
}


def encode(content):
    return {
        "content": base64.b64encode(content).decode(),
        "size": len(content),
        "type": "file",
        "encoding": "base64",
    }


@contextmanager
def played(play):
    class Harness:
        def __init__(self, *, model_id, system_prompt, tools, config, session_id, **_):
            self.args, self.session_id = (model_id, system_prompt, tools, config), session_id

        async def run(self, text):
            model, system, tools, config = self.args
            record = await play(model, system, json.loads(text), tools, config.model_dump(exclude_unset=True))
            usage = record.get("usage", {})
            return SimpleNamespace(output_text=record["output_text"], usage=SimpleNamespace(model_dump=lambda: usage),
                                   tool_calls=[SimpleNamespace(**call) for call in record.get("tool_calls", ())])

    with patch("garmrr.agent.agent.CoreHarness", Harness), patch("core_ai.build_default_registry", ModelRegistry):
        yield
