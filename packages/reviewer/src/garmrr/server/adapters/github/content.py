"""Read review policy, guidance and files from a pinned commit."""

import base64
import json
from pathlib import PurePosixPath
from urllib.parse import quote

from garmrr.agent.models.profile import FOLDER
from garmrr.server.models.config import validate


def load_config(api, root, sha):
    response = api.get(root + "/contents/.garmrr.json", params={"ref": sha})
    if response.status_code == 404:
        return {}
    content = response.raise_for_status().json()
    if content["size"] > 12000:
        raise ValueError("Oversized policy")
    return validate(json.loads(base64.b64decode(content["content"])))


def read(api, root, sha, path):
    if any(part in {"", ".", ".."} for part in path.split("/")):
        return None
    response = api.get(root + "/contents/" + quote(path, safe="/"), params={"ref": sha})
    if response.status_code == 404:
        return None
    item = response.raise_for_status().json()
    if item.get("type") != "file" or item.get("encoding") != "base64":
        return None
    return base64.b64decode(item["content"]).decode(errors="replace")


def profile_paths(api, root, sha):
    response = api.get(f"{root}/contents/{FOLDER}", params={"ref": sha})
    if response.status_code == 404:
        return []
    listed = response.raise_for_status().json()
    paths = [PurePosixPath(item["path"]) for item in listed if item.get("type") == "file"] if isinstance(listed, list) else []
    return sorted(path for path in paths if path.suffix in (".yaml", ".yml"))


def guidance(api, root, sha, paths):
    found = {}
    budget = 8000
    for path in paths:
        text = read(api, root, sha, path) if budget > 0 else None
        if text:
            found[path] = text[:budget]
            budget -= len(found[path])
    return found
