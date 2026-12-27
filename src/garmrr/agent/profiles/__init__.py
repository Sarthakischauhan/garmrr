from importlib.resources import files

from garmrr.agent.models.profile import parse

LEAD = "reviewer"
BUNDLED = {name: parse(name, files(__package__).joinpath(name + ".yaml").read_text(encoding="utf-8"))
           for name in (LEAD, "scout", "skeptic")}
