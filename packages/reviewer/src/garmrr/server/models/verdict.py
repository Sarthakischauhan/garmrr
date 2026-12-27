"""Whether a pull request looks safe to merge. Fixed rules decide, the model only supplies findings."""

import re

from garmrr.server.models.commands import TRUSTED

COMPLETE = "<!-- garmrr-complete -->"
EVENTS = {"safe": ("approve", "APPROVE"), "block": ("block", "REQUEST_CHANGES")}


def decide(severities, complete):
    if "high" in (severities or ()):
        return "block"
    if severities is None or None in severities or not (complete or severities):
        return "unsure"
    return "call" if severities else "safe"


def event(verdict, config, pr):
    setting, name = EVENTS.get(verdict, (None, "COMMENT"))
    if not config.get(setting) or (name == "APPROVE" and pr.get("author_association") not in TRUSTED):
        return "COMMENT"
    return name


def completed(bodies):
    return {m[1] for body in bodies if COMPLETE in body and (m := re.search(r"<!-- garmrr:([0-9a-f]+):", body))}
