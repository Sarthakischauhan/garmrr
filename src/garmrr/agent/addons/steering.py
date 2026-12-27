"""Pass on what people write while the agent works, and remember what it got to see."""

import asyncio
import json

from core_harness import Addon

from garmrr.agent.prompts import HEARD


class Steering(Addon):
    name = "steering"

    def __init__(self, listen):
        self.listen, self.task, self.heard = listen, None, []

    def attach(self, harness):
        self.harness = harness
        harness.sink.subscribe(self.event)

    async def before_run(self, **_):
        self.task = asyncio.create_task(self.listen(self.send))

    async def send(self, id, data):
        await self.harness.send(f"{HEARD}\n\n{json.dumps(data, ensure_ascii=False)}", payload={"comment": id})

    def event(self, name, payload):
        if name == "message_injected" and payload.get("agent_id") == self.harness.agent_id:
            if id := (payload.get("payload") or {}).get("comment"):
                self.heard.append(id)

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
