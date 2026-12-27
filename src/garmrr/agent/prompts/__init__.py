from importlib.resources import files

from garmrr.agent.skills import BUNDLED


def load(name):
    return files(__package__).joinpath(name + ".md").read_text(encoding="utf-8").strip()


REVIEW = load("review") + "\n\n# Writing the review\n\n" + BUNDLED["write-review"].text
SETTLE = "\n\n# Earlier findings\n\n" + BUNDLED["settle-findings"].text
HELPER = load("helper")
ASK = load("ask")
HEARD = load("heard")
