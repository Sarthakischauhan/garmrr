"""Who an agent is: a named YAML file with instructions and, if wanted, a model, an effort, tools, skills and MCP servers.

The same fields as a Symphony agent profile, plus description, effort, skills, mcp, wakes and face. A profile that wakes on an
event is an agent of its own. The others work for the reviewer.
"""

import re
from dataclasses import dataclass

import yaml

FOLDER = ".agents/profiles"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
EFFORTS = {"minimal", "low", "medium", "high", "xhigh"}
TOOLS = {"bash", "read_file", "search_code", "git_history", "read_diff", "spawn_agent", "codemode"}
EVENTS = {"merged"}
FACE = re.compile(r"[^\x00-\x7f\s]{1,8}")
FIELDS = {"name", "description", "instructions", "model", "effort", "tools", "skills", "mcp", "wakes", "face"}
INSTRUCTIONS, DESCRIPTION, MOST = 20_000, 300, 10


@dataclass(frozen=True)
class Profile:
    name: str
    instructions: str
    description: str
    model: str | None = None
    effort: str | None = None
    tools: tuple[str, ...] | None = None
    skills: tuple[str, ...] = ()
    mcp: tuple[str, ...] = ()
    wakes: tuple[str, ...] = ()
    face: str = "🐾"

    def allows(self, tool):
        return self.tools is None or tool in self.tools

    def introduce(self, rules):
        return f"{self.instructions}\n\n# The job\n\n{rules}"


def names(data, field):
    listed = data.get(field) or []
    if not isinstance(listed, list) or not all(isinstance(name, str) and NAME.fullmatch(name) for name in listed):
        raise ValueError(f"{field} must be a list of names")
    if len(listed) > MOST:
        raise ValueError(f"{field} may have up to {MOST} names")
    return tuple(dict.fromkeys(listed))


def parse(name, text, base=None):
    """Read a profile. What it leaves out comes from base, the built-in profile that it changes."""
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError):
        raise ValueError("it is not valid YAML") from None
    if not NAME.fullmatch(name):
        raise ValueError("its name may only have letters, digits, - and _")
    if not isinstance(data, dict):
        raise ValueError("it must be a mapping")
    if unknown := {str(key) for key in data} - FIELDS:
        raise ValueError(f"it has {'an unknown field' if len(unknown) == 1 else 'unknown fields'}")
    if data.get("name", name) != name:
        raise ValueError("its name must match the file name")
    if base:
        data = {k: list(v) if isinstance(v, tuple) else v for k, v in vars(base).items()} | data
    words = {key: data.get(key) or "" for key in ("instructions", "description", "model")}
    if not all(isinstance(value, str) for value in words.values()):
        raise ValueError("instructions, description and model must be text")
    words = {key: value.strip() for key, value in words.items()}
    if not 0 < len(words["instructions"]) <= INSTRUCTIONS:
        raise ValueError(f"instructions must be 1 to {INSTRUCTIONS} characters")
    description = words["description"] or words["instructions"].split("\n", 1)[0]
    effort, tools = data.get("effort"), data.get("tools")
    if effort is not None and not (isinstance(effort, str) and effort in EFFORTS):
        raise ValueError("effort must be minimal, low, medium, high or xhigh")
    if tools is not None and not (isinstance(tools, list) and all(isinstance(tool, str) for tool in tools)):
        raise ValueError("tools must be a list of names")
    if tools and not TOOLS.issuperset(tools):
        raise ValueError(f"tools may only name {', '.join(sorted(TOOLS))}")
    wakes, face = names(data, "wakes"), data.get("face") or "🐾"
    if not EVENTS.issuperset(wakes):
        raise ValueError(f"wakes may only name {', '.join(sorted(EVENTS))}")
    if not (isinstance(face, str) and FACE.fullmatch(face)):
        raise ValueError("face must be an emoji")
    return Profile(name, words["instructions"], " ".join(description.split())[:DESCRIPTION], words["model"] or None, effort,
                   None if tools is None else tuple(tools), names(data, "skills"), names(data, "mcp"), wakes, face)
