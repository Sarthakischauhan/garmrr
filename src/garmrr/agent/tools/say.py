"""How an agent that an event woke speaks: one comment, or nothing at all."""

from core_harness import Tool

from garmrr.agent.models.markdown import prose

MOST = 1500


class Say:
    def __init__(self):
        self.text = None

    async def say(self, text=None):
        try:
            self.text = prose(text, MOST)
        except ValueError as error:
            return f"refused: {error}"
        return "accepted"

    def tool(self):
        return Tool(self.say, name="say", description=(
            "Post one comment on the pull request when you stop. Only for something that people should act on. "
            "Calling it again replaces what you said."
        ), parameters={"type": "object", "required": ["text"], "properties": {
            "text": {"type": "string", "maxLength": MOST, "description": "The comment, in GitHub Markdown"}}})
