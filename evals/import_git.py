"""Build a replay case from a local git checkout, two commits and a labels file. No network.

python -m evals.import_git --repo ../symphony --base 1a2b3c --head 4d5e6f \
    --labels labels/symphony-412.json --source symphony --dataset-version 2026-12-19
"""
import argparse
import json
import subprocess
from pathlib import Path

from evals import ROOT
from evals.replay import SOURCES, check

LABELS = ("id", "title", "body", "tags", "split")
DEFECT = ("id", "path", "lines", "side", "root_cause", "description")


def git(repo, *args, data=None):
    return subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True, check=True).stdout


def tree(repo, sha, max_bytes):
    names = [n.decode() for n in git(repo, "ls-tree", "-r", "-z", "--name-only", sha).split(b"\0") if n]
    skipped = {n for n in names if "\n" in n}
    names = [n for n in names if n not in skipped]
    out = git(repo, "cat-file", "--batch", data="".join(f"{sha}:{n}\n" for n in names).encode())
    files, pos = {}, 0
    for name in names:
        end = out.index(b"\n", pos)
        header = out[pos:end].split()
        pos = end + 1
        if header[-1] == b"missing":
            skipped.add(name)
            continue
        size = int(header[2])
        blob = out[pos : pos + size]
        pos += size + 1
        try:
            if header[1] != b"blob" or size > max_bytes or b"\0" in blob:
                raise ValueError
            files[name] = blob.decode()
        except ValueError:
            skipped.add(name)
    return files, skipped


def history(repo, sha, count):
    if count <= 0:
        return []
    out = git(repo, "log", f"-n{count}", "--name-only", "--format=%x1e%H%x1f%cI%x1f%B%x1f", sha)
    entries = []
    for record in out.decode(errors="replace").split("\x1e")[1:]:
        sha, date, message, names = record.split("\x1f")
        entries.append({"sha": sha, "date": date, "message": message.strip(),
                        "files": [n for n in names.split("\n") if n]})
    return entries


def build(repo, base, head, labels, source, version=None, context="all", commits=20, max_bytes=200_000):
    base, head = (git(repo, "rev-parse", "--verify", f"{r}^{{commit}}").decode().strip() for r in (base, head))
    old, skip_old = tree(repo, base, max_bytes)
    new, skip_new = tree(repo, head, max_bytes)
    for path in skip_old | skip_new:
        old.pop(path, None)
        new.pop(path, None)
    common = {p: t for p, t in old.items() if new.get(p) == t}
    if context == "changed":
        common = {}
    case = {k: labels[k] for k in LABELS if k in labels}
    case.update(
        source=source,
        origin={"base": base, "head": head, "dataset": {"name": source, "version": version}},
        base={p: t for p, t in old.items() if new.get(p) != t},
        head={p: t for p, t in new.items() if old.get(p) != t},
        common=common,
        history=history(repo, base, commits),
        defects=[{k: d[k] for k in DEFECT if k in d} for d in labels["defects"]],
        false_alarms=[{k: d[k] for k in DEFECT if k in d} for d in labels.get("false_alarms", [])],
        tags=labels.get("tags", []),
    )
    case.setdefault("body", "")
    check(case)
    return case


def main(argv=None):
    p = argparse.ArgumentParser(description="Build a replay case from local git commits and labels.")
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--labels", required=True, help='JSON {"id","title","body","defects":[...],"tags","split"}')
    p.add_argument("--source", choices=sorted(SOURCES), required=True)
    p.add_argument("--dataset-version", help="dataset release, tag or commit the labels came from")
    p.add_argument("--context", choices=["all", "changed"], default="all",
                   help="include unchanged files (needed for tools mode) or only changed ones")
    p.add_argument("--history", type=int, default=20, help="commits before base to include")
    p.add_argument("--max-bytes", type=int, default=200_000)
    p.add_argument("--out", default=str(ROOT / "evals" / "cases"))
    args = p.parse_args(argv)
    labels = json.loads(Path(args.labels).read_text())
    case = build(args.repo, args.base, args.head, labels, args.source, args.dataset_version,
                 args.context, args.history, args.max_bytes)
    out = Path(args.out) / f"{case['id']}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(case, indent=1, ensure_ascii=False) + "\n")
    print(f"wrote {out}: {len(case['base'])} base, {len(case['head'])} head, "
          f"{len(case['common'])} unchanged files, {len(case['defects'])} defects")


if __name__ == "__main__":
    main()
