"""Record model sessions once, then replay them offline."""

import hashlib
import json
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from garmrr.agent import agent
from garmrr.agent.settings import policy


class Cassettes:
    def __init__(self, folder, mode):
        self.folder, self.mode, self.records, self.run = Path(folder or "."), mode, [], agent.run

    def path(self, request):
        text = json.dumps(dict(request, tools=sorted(request["tools"])), ensure_ascii=False, sort_keys=True)
        return self.folder / f"review-{hashlib.sha256(text.encode()).hexdigest()[:24]}.json"

    async def __call__(self, model, prompt, data, tools=(), limits=None, outcome=None, profile=None, addons=(), history=None):
        profiles = [profile, *(helper for addon in addons for helper in addon.profiles.values())]
        path = self.path(dict(model=model, effort=policy().defaults.reasoning_effort,
                              system=prompt, profiles=repr(profiles), data=data, tools=[t.name for t in tools]))
        if self.mode == "replay":
            record = dict(json.loads(path.read_text()), model=model)
        else:
            record = await self.run(model, prompt, data, tools, limits, outcome, profile, addons, history)
        if self.mode == "record":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(record, ensure_ascii=False, indent=1))
        self.records.append(record)
        return record


@contextmanager
def cassettes(folder=None, mode="live"):
    tape = Cassettes(folder, mode)
    with patch.object(agent, "run", tape):
        yield tape
