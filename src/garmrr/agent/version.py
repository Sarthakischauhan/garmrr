"""Which agent made a review, so that two of them can be compared.

Raise VERSION when a change should make reviews different. The part after the plus is a hash of every file the agent is made
of, so two agents with the same version but different files never look the same.
"""

import hashlib
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path

VERSION = "0.0.13"


def fingerprint(folder):
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.suffix in (".py", ".md", ".yaml") and path.name != "README.md":
            digest.update(path.relative_to(folder).as_posix().encode() + b"\0" + path.read_bytes() + b"\0")
    return digest.hexdigest()[:8]


@lru_cache
def agent_version():
    return f"{VERSION}+{fingerprint(Path(__file__).parent)}"


def harness():
    return dict(agent=agent_version(), **{name: version(name) for name in ("symphony-core", "symphony-harness")})
