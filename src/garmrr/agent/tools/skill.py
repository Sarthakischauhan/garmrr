"""Open a skill. The agent sees every description and reads a text only when the job comes up."""

from core_harness import Tool


class Skills:
    def __init__(self, skills):
        self.skills = {skill.name: skill for skill in skills}

    async def skill(self, name=None):
        found = self.skills.get(name)
        if found is None:
            return f"error: name must be one of {', '.join(self.skills)}"
        return found.text + (f"\n\nOther files of this skill are in {found.folder} of the base branch." if found.folder else "")

    def tool(self):
        listed = "\n".join(f"- {skill.name}: {skill.description}" for skill in self.skills.values())
        return Tool(self.skill, name="skill", parallel=True, description=(
            f"Open the instructions for a job before you start it. Skip the ones that do not fit this change. Skills:\n{listed}"
        ), parameters={"type": "object", "required": ["name"], "properties": {
            "name": {"type": "string", "enum": list(self.skills)}}})
