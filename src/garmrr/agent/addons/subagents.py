"""Symphony's own subagents, told who the profiles are and how much time and money a review has.

The reviewer briefs a helper however it likes, with or without a profile, waits for it or carries on, and can write to it again.
"""

import asyncio
import time

from core_harness import Addon, ChildConfig, CompactionAddon, PersistenceAddon, SubagentAddon

from garmrr.agent.addons.trace import Trace
from garmrr.agent.memory import Memory
from garmrr.agent.prompts import HELPER
from garmrr.agent.settings import Settings, policy

OWN = ("spawn_agent", "message_agent", "report", "finish", "skill", "mcp")
ENDED = ("agent_completed", "agent_failed")


class Helper(Addon):
    name = "helper"

    def __init__(self, team, who):
        self.team, self.who = team, who
        self.trace, self.elapsed = Trace(who.name if who else "helper"), None

    def attach(self, harness):
        self.id, self.model, self.started = harness.agent_id, harness.model_id, time.monotonic()
        seconds = None if self.team.left_seconds is None else max(1, self.team.left_seconds / 2)
        harness.limits = self.team.lead.limits.model_copy(update={"max_runtime_seconds": seconds})
        harness.max_turns = self.team.lead.max_turns
        if self.who:
            harness.reasoning_effort = self.who.effort or harness.reasoning_effort
            for tool in self.team.equip(self.who):
                harness.register_tool(tool)


class Subagents(SubagentAddon):
    def __init__(self, profiles, files, equip, seconds=None):
        super().__init__(exclude_tools=OWN, configure=self.profile, background=True)
        self.profiles = {profile.name: profile for profile in profiles}
        self.equip, self.left = equip, policy().subagents
        self.rules = HELPER + "\n\n# Changed files\n\n" + "\n".join(f"- {file['filename']}" for file in files)
        self.deadline = None if seconds is None else time.monotonic() + seconds
        self.helpers, self.answers = [], {name: [] for name in self.profiles}
        self.news = asyncio.Event()

    @property
    def left_seconds(self):
        return None if self.deadline is None else self.deadline - time.monotonic()

    @property
    def sessions(self):
        return [dict(profile=h.trace.profile, model=h.model, usage=h.trace.used,
                     elapsed=round(h.elapsed or time.monotonic() - h.started, 3)) for h in self.helpers]

    def attach(self, harness):
        super().attach(harness)
        self.lead = harness
        harness.sink.subscribe(self.heard)
        models = policy().profile_models
        choice = f"model_id can be {', '.join(models)}" if models else "Leave model_id out"
        roster = "\n".join(f"- {profile.name}: {profile.description}" for profile in self.profiles.values())
        harness.tools["spawn_agent"].description += (
            " A helper works in the same checkout and has the list of changed files. Most small changes need none. Check what "
            "matters in an answer before you rely on it. If only waiting is left, reply without a tool call: the next answer "
            f"starts your next turn. {choice}. Leave profile out for a job of your own, or use one of these:\n{roster}")

    def profile(self, *, profile=None, model_id=None, **_):
        who = self.profiles.get(profile)
        if profile and who is None:
            raise ValueError(f"profile must be one of {', '.join(self.profiles)}, or left out")
        if self.left == 0:
            raise ValueError("no helpers left for this review. Finish it yourself or write to one you have")
        if self.left is not None:
            self.left -= 1
        helper = Helper(self, who)
        self.helpers.append(helper)
        return ChildConfig(
            model_id=policy().allowed(model_id) or policy().allowed(who and who.model) or self.lead.model_id,
            system_prompt=who.introduce(self.rules) if who else self.rules,
            tool_names=(*who.tools, "read_diff") if who and who.tools is not None else None,
            addon_factory=lambda _: [
                helper.trace, CompactionAddon(), PersistenceAddon(Memory(Settings.load().session_dir)), helper])

    def heard(self, name, payload):
        if name == "inbox_item_received" and payload.get("agent_id") == self.lead.agent_id:
            self.news.set()
        helper = next((h for h in self.helpers if name in ENDED and h.id == payload.get("child_id")), None)
        if helper:
            helper.elapsed = time.monotonic() - helper.started
            if helper.who and payload.get("output_text"):
                self.answers[helper.who.name].append(payload["output_text"])

    async def after_turn(self, *, had_tool_calls, **_):
        running = [r.task for r in self.lead.child_tasks.values() if r.task and not r.task.done()]
        if running and not had_tool_calls and not self.news.is_set():
            news = asyncio.create_task(self.news.wait())
            await asyncio.wait([*running, news], timeout=self.left_seconds, return_when=asyncio.FIRST_COMPLETED)
            news.cancel()
        self.news.clear()

    async def after_run(self, **_):
        await self.lead.shutdown_children()
