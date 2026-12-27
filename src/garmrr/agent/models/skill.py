"""How to do one job: a SKILL.md with a name, a description that is always visible, and a text that is opened when needed."""

import re
from dataclasses import dataclass

import yaml

FOLDER = ".agents/skills"
PARTS = re.compile(r"---\n(.*?)\n---(?:\n(.*))?", re.S)
TEXT, DESCRIPTION = 30_000, 500


@dataclass(frozen=True)
class Skill:
    name: str
    description: str
    text: str
    folder: str | None = None


def parse(name, text, folder=None):
    parts = PARTS.fullmatch(text.replace("\r\n", "\n"))
    if parts is None:
        raise ValueError("it must start with a name and a description between two --- lines")
    try:
        head = yaml.safe_load(parts[1])
    except (yaml.YAMLError, RecursionError):
        raise ValueError("the part between the --- lines is not valid YAML") from None
    if not isinstance(head, dict) or not isinstance(head.get("description"), str) or not head["description"].strip():
        raise ValueError("it has no description")
    if head.get("name", name) != name:
        raise ValueError("its name must match its folder")
    body = (parts[2] or "").strip()
    if not 0 < len(body) <= TEXT:
        raise ValueError(f"its text must be 1 to {TEXT} characters")
    return Skill(name, " ".join(head["description"].split())[:DESCRIPTION], body, folder)
