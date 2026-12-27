"""The rules for a repository's .garmrr.json."""

GUIDANCE = ["AGENTS.md", "CLAUDE.md"]
KEYS = {"rules", "exclude", "automatic", "path_rules", "guidance", "min_severity", "approve", "block", "labels"}


def validate(config):
    if not isinstance(config, dict) or set(config) - KEYS:
        raise ValueError("Unknown policy")
    for name in ("rules", "exclude", "guidance"):
        if not strings(config.get(name, [])):
            raise ValueError(name)
    if len(config.get("guidance", [])) > 10:
        raise ValueError("guidance")
    scoped = config.get("path_rules", [])
    if not isinstance(scoped, list) or len(scoped) > 30 or not all(
        isinstance(r, dict)
        and set(r) == {"path", "rules"}
        and isinstance(r["path"], str)
        and strings(r["rules"])
        for r in scoped
    ):
        raise ValueError("path_rules")
    if type(config.get("automatic", True)) is not bool:
        raise ValueError("automatic")
    for name in ("approve", "block"):
        if type(config.get(name, False)) is not bool:
            raise ValueError(name)
    if type(config.get("labels", False)) is not bool and not strings(config["labels"]):
        raise ValueError("labels")
    if config.get("min_severity", "medium") not in ("medium", "high"):
        raise ValueError("min_severity")
    return config


def strings(values):
    return isinstance(values, list) and all(isinstance(v, str) for v in values)
