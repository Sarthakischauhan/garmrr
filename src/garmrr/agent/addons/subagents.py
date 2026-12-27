"""Let the reviewer ask other profiles for help, within the limits of the review."""

import time

from core_harness import ChildConfig, CompactionAddon, SubagentAddon, Tool

from garmrr.agent.addons.journal import Journal
from garmrr.agent.addons.trace import Trace
from garmrr.agent.prompts import HELPER
from garmrr.agent.settings import Settings, policy

OWN = ("spawn_agent", "report", "finish", "skill", "mcp")


class Subagents(SubagentAddon):
    def __init__(self, profiles, files, equip, seconds=None):
        super().__init__(exclude_tools=OWN)
        self.profiles = {profile.name: profile for profile in profiles}
        self.equip = equip
        self.files = "\n".join(f"- {file['filename']}" for file in files)
        self.deadline = None if seconds is None else time.monotonic() + seconds
        self.left = policy().subagents
        self.sessions, self.answers = [], {name: [] for name in self.profiles}

    def build_child(self, parent, identity, *, config):
        child = super().build_child(parent, identity, config=config)
        seconds = None if self.deadline is None else max(1, (self.deadline - time.monotonic()) / 2)
        child.limits = parent.limits.model_copy(update={"max_runtime_seconds": seconds})
        child.max_turns, who = parent.max_turns, self.profiles[identity.label]
        child.reasoning_effort = who.effort or parent.reasoning_effort
        for tool in self.equip(who):
            child.register_tool(tool)
        return child

    def make_spawn_tool(self, harness):
        async def spawn_agent(profile=None, task=None):
            who = self.profiles.get(profile)
            if who is None:
                return f"error: profile must be one of {', '.join(self.profiles)}"
            if not isinstance(task, str) or not task.strip():
                return "error: task must not be empty"
            if self.left == 0:
                return "error: no helpers left for this review. Finish it yourself"
            if self.left is not None:
                self.left -= 1
            model = policy().allowed(who.model)
            started, trace = time.monotonic(), Trace(who.name)
            try:
                result = await self.spawn(harness, f"{task}\n\nChanged files:\n{self.files}", label=who.name, config=ChildConfig(
                    model_id=model, system_prompt=who.introduce(HELPER),
                    tool_names=None if who.tools is None else (*who.tools, "read_diff"),
                    addon_factory=lambda _: [trace, CompactionAddon(), Journal(Settings.load().session_dir)]))
            finally:
                self.sessions.append(dict(profile=who.name, model=model or harness.model_id, usage=trace.used,
                                          elapsed=round(time.monotonic() - started, 3)))
            if not result.output_text:
                return "error: the helper said nothing"
            self.answers[who.name].append(result.output_text)
            return result.output_text

        roster = "\n".join(f"- {profile.name}: {profile.description}" for profile in self.profiles.values())
        return Tool(spawn_agent, name="spawn_agent", parallel=True, description=(
            "Ask another agent for help and wait for its answer. It has its own context, works in the same checkout and knows "
            "only what you write in task. Ask several in one turn to run them side by side. Most reviews need none. "
            f"Check what matters in an answer before you rely on it. Profiles:\n{roster}"
        ), parameters={"type": "object", "required": ["profile", "task"], "properties": {
            "profile": {"type": "string", "enum": list(self.profiles)},
            "task": {"type": "string", "description": "The question, with the paths, lines and facts needed to answer it"},
        }})
