from importlib.resources import files

from garmrr.agent.models.skill import parse

BUNDLED = {name: parse(name, files(__package__).joinpath(name, "SKILL.md").read_text(encoding="utf-8"))
           for name in ("settle-findings", "write-review")}
