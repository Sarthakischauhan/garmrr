"""What garmrr tells every agent. Who the agent is comes from its profile, and how to do a special job from a skill."""

from importlib.resources import files


def load(name):
    return files(__package__).joinpath(name + ".md").read_text(encoding="utf-8").strip()


AGENT = load("agent")
HELPER = load("helper")
HEARD = load("heard")
EVENT = load("event")
