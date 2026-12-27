"""The skills for one review: garmrr's own, and the ones in .agents/skills that a profile asks for."""

from garmrr.agent.models.skill import FOLDER, parse
from garmrr.agent.skills import BUNDLED

MOST = 20


def load(pull, sha, profiles):
    found, warnings = {}, []
    wanted = sorted({name for profile in profiles for name in profile.skills})
    for name in wanted[:MOST]:
        folder = f"{FOLDER}/{name}"
        text = pull.text(sha, f"{folder}/SKILL.md")
        if text is None:
            if name not in BUNDLED:
                warnings.append(f"Ignored the skill `{name}`: there is no {folder}/SKILL.md on the base branch")
            continue
        try:
            found[name] = parse(name, text, folder)
        except ValueError as error:
            warnings.append(f"Ignored the skill `{name}`: {error}")
    if len(wanted) > MOST:
        warnings.append(f"Ignored {len(wanted) - MOST} of {len(wanted)} skills: only the first {MOST} by name are read")
    return BUNDLED | found, warnings
