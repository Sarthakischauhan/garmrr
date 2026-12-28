"""The agent profiles for one review: garmrr's own, and the ones that the repository keeps in .agents/profiles.

A file with the name of a built-in profile changes only the fields it has."""

from garmrr.agent.models.profile import NAME, parse
from garmrr.agent.profiles import BUNDLED
from garmrr.agent.settings import policy

MOST = 20


def load(pull, sha):
    found, warnings, seen = {}, [], set()
    paths = pull.profile_paths(sha)
    for path in paths[:MOST]:
        name = path.stem
        try:
            if name in seen:
                raise ValueError("another file has the same name")
            seen.add(name)
            if (text := pull.text(sha, str(path))) is not None:
                found[name] = parse(name, text, BUNDLED.get(name))
        except ValueError as error:
            warnings.append(f"Ignored the profile {f'`{name}`' if NAME.fullmatch(name) else 'with an odd name'}: {error}")
    if len(paths) > MOST:
        warnings.append(f"Ignored {len(paths) - MOST} of {len(paths)} profiles: only the first {MOST} by file name are read")
    for name in sorted({name for profile in found.values() for name in profile.mcp} - set(policy().mcp)):
        warnings.append(f"Ignored the MCP server `{name}`: whoever runs garmrr has not set it up")
    return BUNDLED | found, warnings
