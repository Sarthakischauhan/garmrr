"""Standalone stdlib program copied to a Sprite. It clones the pinned commits, base next to head."""

import json
import os
import shutil
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

HOME = Path(__file__).resolve().parent
ROOT = HOME / "review"
DEPTH = 50


def clone(url, base, head, exclude, paths):
    repo, auth = HOME / "repo.git", HOME / "git-auth"
    env = dict(os.environ, GIT_DIR=str(repo), GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=str(auth),
               GIT_TERMINAL_PROMPT="0", GIT_LFS_SKIP_SMUDGE="1", LC_ALL="C")
    scheme = url.split(":", 1)[0]

    def git(*args, **extra):
        command = ["git", "-c", "protocol.allow=never", "-c", f"protocol.{scheme}.allow=always", *args]
        return subprocess.run(command, env=dict(env, **extra), check=True, stdout=subprocess.PIPE).stdout

    try:
        git("init", "-q", "--bare", "--template=")
        git("fetch", "-q", "--no-tags", f"--depth={DEPTH}", url, *dict.fromkeys((head, base)))
    finally:
        auth.unlink(missing_ok=True)
    for name, sha in (("head", head), ("base", base)):
        tree = ROOT / name
        tree.mkdir(parents=True)
        index = dict(GIT_INDEX_FILE=str(HOME / (name + ".index")), GIT_WORK_TREE=str(tree))
        git("read-tree", sha, **index)
        git("checkout-index", "-a", "-f", f"--prefix={tree}/", **index)
        for folder, _, files in os.walk(tree):
            for file in files:
                path = Path(folder, file)
                if any(fnmatchcase(path.relative_to(tree).as_posix(), p) for p in exclude):
                    path.unlink()
    (ROOT / "history.json").write_text(json.dumps(history(git, repo, head, exclude, paths)))
    shutil.rmtree(repo)


def history(git, repo, head, exclude, paths):
    shallow = repo / "shallow"
    cut = set(shallow.read_text().split()) if shallow.exists() else set()
    entries = []
    for path in [p for p in paths if not any(fnmatchcase(p, e) for e in exclude)][:10]:
        log = git("log", "-6", "--format=%H%x00%cI%x00%B%x01", head, "--", ":(literal)" + path)
        for row in log.decode("utf-8", "replace").split("\x01"):
            sha, _, rest = row.strip().partition("\x00")
            date, _, message = rest.partition("\x00")
            if sha and sha not in cut:
                entries.append(dict(path=path, sha=sha, date=date, message=message[:500]))
    return entries


if __name__ == "__main__":
    clone(**json.loads((HOME / "request").read_text()))
