"""Safe extraction of GitHub archives for local snapshots."""

import shutil
import tarfile
from fnmatch import fnmatchcase

MAX_FILE = 1_000_000
MAX_FILES = 20_000
MAX_BYTES = 300_000_000


def extract(raw, tree, exclude):
    count = total = 0
    top = None
    with tarfile.open(fileobj=raw, mode="r:*") as archive:
        for member in archive:
            name = member.name
            parts = name.split("/")
            if len(parts) < 2 or name.startswith("/") or "\\" in name:
                continue
            top = parts[0] if top is None else top
            if parts[0] != top:
                continue
            parts = [p for p in parts[1:] if p not in ("", ".")]
            rel = "/".join(parts)
            if not member.isfile() or not parts or ".." in parts or member.size > MAX_FILE:
                continue
            if any(fnmatchcase(rel, p) for p in exclude):
                continue
            count += 1
            total += member.size
            if count > MAX_FILES or total > MAX_BYTES:
                raise ValueError("snapshot too large")
            dest = tree / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            with archive.extractfile(member) as source, open(dest, "wb") as out:
                shutil.copyfileobj(source, out)
