"""Replay labeled pull requests through the reviewer and score its findings.

python -m evals.replay --cases evals/cases --mode diff --cassettes evals/cassettes/diff \
    --cassette-mode replay --out evals/results/diff.json
"""
import argparse
import asyncio
import difflib
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from base64 import b64encode
from contextlib import nullcontext
from fnmatch import fnmatchcase
from pathlib import Path
from urllib.parse import unquote

from evals import ROOT, grade
from evals.cassettes import cassettes
from garmrr.agent import prompts
from garmrr.agent.codebase import local
from garmrr.agent.models.comment import rank
from garmrr.agent.profiles import BUNDLED
from garmrr.agent.session import file_rules, review_files, select
from garmrr.agent.settings import policy
from garmrr.agent.version import harness
from garmrr.sandbox import docker
from garmrr.server.adapters.github.content import guidance, load_config
from garmrr.server.models.config import GUIDANCE
from garmrr.server.settings import Settings

SOURCES = {"handmade", "cr-bench", "swe-prbench", "symphony", "garmrr"}
KEPT = ("path", "line", "side", "start_line", "body", "proven")
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def safe_path(path):
    parts = path.split("/")
    return not path.startswith("/") and "\\" not in path and all(p not in {"", ".", ".."} for p in parts)


def check(case):
    if not SAFE_ID.fullmatch(case["id"]):
        raise ValueError(f"Bad case id {case['id']!r}")
    if case["source"] not in SOURCES:
        raise ValueError(f"{case['id']}: unknown source {case['source']!r}")
    for name in ("base", "head", "common"):
        bad = [p for p in case.get(name, {}) if not safe_path(p)]
        if bad:
            raise ValueError(f"{case['id']}: unsafe paths {bad}")
    base, head = trees(case)
    for defect in case["defects"]:
        side, tree = ("base", base) if defect.get("side") == "LEFT" else ("head", head)
        if defect["path"] not in tree or not defect["lines"]:
            raise ValueError(f"{case['id']}: defect {defect['id']} is not in {side}")


def load(folder, ids=(), split="all"):
    digest = hashlib.sha256()
    cases = []
    for path in sorted(Path(folder).glob("*.json")):
        raw = path.read_bytes()
        case = json.loads(raw)
        if (ids and case["id"] not in ids) or split not in ("all", case.get("split", "dev")):
            continue
        check(case)
        digest.update(path.name.encode() + b"\0" + raw)
        cases.append(case)
    missing = set(ids) - {c["id"] for c in cases}
    if missing:
        raise SystemExit(f"Unknown cases: {', '.join(sorted(missing))}")
    return cases, digest.hexdigest()


def trees(case):
    common = case.get("common", {})
    return {**common, **case["base"]}, {**common, **case["head"]}


def patch(old, new):
    lines = difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=3)
    return "\n".join(list(lines)[2:])


def changed_files(base, head):
    files = []
    for path in sorted(base.keys() | head.keys()):
        old, new = base.get(path), head.get(path)
        if old != new:
            status = "added" if old is None else "removed" if new is None else "modified"
            files.append({"filename": path, "status": status, "patch": patch(old or "", new or "")})
    return files


class Contents:
    def __init__(self, tree):
        self.tree = tree

    def get(self, url, params=None):
        self.text = self.tree.get(unquote(url.split("/contents/", 1)[1]))
        self.status_code = 404 if self.text is None else 200
        return self

    def raise_for_status(self):
        return self

    def json(self):
        data = self.text.encode()
        return {"type": "file", "encoding": "base64", "size": len(data), "content": b64encode(data).decode()}


def write_tree(folder, files):
    folder.mkdir(parents=True, exist_ok=True)
    for path, text in files.items():
        target = folder / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
    return folder


def snapshot(case, root):
    folder = root / case["id"]
    for name, tree in zip(("base", "head"), trees(case)):
        write_tree(folder / name, tree)
    (folder / "history.json").write_text(json.dumps(case.get("history", [])))
    return {"base": f"{case['id']}/base", "head": f"{case['id']}/head", "history": f"{case['id']}/history.json"}


def machine(pr):
    if "snapshot" in pr and Settings.load().backend == "docker":
        return docker.Sandbox(policy().sandbox, local(pr))
    return nullcontext()


def tokens(usage):
    usage = usage or {}
    pick = lambda *names: next((usage[n] for n in names if usage.get(n) is not None), 0)  # noqa: E731
    return pick("prompt_tokens", "input_tokens"), pick("completion_tokens", "output_tokens")


async def review_case(case, args, root):
    base, head = trees(case)
    files = changed_files(base, head)
    result = {
        "id": case["id"],
        "source": case["source"],
        "split": case.get("split", "dev"),
        "tags": case.get("tags", []),
        "defects": [{k: d[k] for k in ("id", "path", "lines", "side", "root_cause") if k in d} for d in case["defects"]],
        "false_alarms": case.get("false_alarms", []),
        "files": [], "skipped": [], "excluded": [], "findings": [], "summary": [], "error": None,
    }
    log = []
    started = time.monotonic()
    try:
        repo = Contents(base)
        config = load_config(repo, "", "base")
        chosen = select(files, config)[0]
        sent = {f["filename"] for f in chosen}
        excluded = config.get("exclude", [])
        result["excluded"] = [f["filename"] for f in files if any(fnmatchcase(f["filename"], p) for p in excluded)]
        result["files"] = sorted(sent)
        result["skipped"] = [f["filename"] for f in files if f["filename"] not in sent | set(result["excluded"])]
        pr = {
            "title": case["title"],
            "body": case.get("body") or "",
            "min_severity": config.get("min_severity", "medium"),
            "guidance": guidance(repo, "", "base", config.get("guidance", GUIDANCE)),
            "rejected": [],
            "rules": file_rules(config, chosen),
        }
        if excluded:
            pr["exclude"] = excluded
        if args.mode == "tools":
            pr["snapshot"] = snapshot(case, root)
        if chosen:
            async with machine(pr) as sandbox:
                with cassettes(args.cassettes, args.cassette_mode) as tape:
                    report = await review_files(pr, chosen, sandbox, model=args.model)
            log += tape.records
            result["summary"].append(report["summary"])
            result["skipped"] += report.get("unread") or []
            result.update({name: [report[name]] for name in ("coverage", "rejected") if name in report})
            result["findings"] = [{k: c[k] for k in KEPT if k in c} for c in rank(report["comments"])]
    except Exception as error:
        result["error"] = f"{type(error).__name__}: {error}"[:500]
        result["findings"] = []
    elapsed = time.monotonic() - started
    used = [tokens(r.get("usage")) for r in log]
    result["sessions"] = [
        {"stage": r.get("stage"), "elapsed": r.get("elapsed"), "tool_calls": len(r.get("tool_calls") or [])}
        for r in log
    ]
    result["tool_calls"] = [dict(c, stage=r.get("stage")) for r in log for c in r.get("tool_calls") or []]
    result["tokens"] = {"input": sum(u[0] for u in used), "output": sum(u[1] for u in used)}
    result["cost"] = round(
        (result["tokens"]["input"] * args.price_in + result["tokens"]["output"] * args.price_out) / 1e6, 6
    )
    result["elapsed"] = round(elapsed, 3)
    result["model_elapsed"] = round(sum(r.get("elapsed") or 0 for r in log), 3)
    result["latency"] = result["model_elapsed"] if args.cassette_mode == "replay" else result["elapsed"]
    return result


def prompt_version(module=prompts):
    constants = {k: v for k, v in vars(module).items() if k.isupper() and isinstance(v, str)}
    return hashlib.sha256(json.dumps([constants, repr(BUNDLED)], sort_keys=True).encode()).hexdigest()[:16]


def commit():
    try:
        head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], capture_output=True, text=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return head.stdout.strip() + ("+dirty" if dirty.stdout.strip() else "")


def limits():
    numbers = policy().model_dump()
    env = {k: v for k, v in os.environ.items()
           if k.startswith(("REVIEW_", "GARMRR_")) and not re.search("KEY|SECRET|TOKEN", k)}
    return json.loads(json.dumps({"worker": numbers.pop("worker"), "reviewer": numbers, "env": env}, default=str))


def pins(args, cases, digest):
    return {
        "suite": digest,
        "cases": [c["id"] for c in cases],
        "sources": sorted({c["source"] for c in cases}),
        "versions": sorted({"{name}@{version}".format(**c["origin"]["dataset"]) for c in cases if c.get("origin")}),
        "split": args.split,
        "model": args.model,
        "mode": args.mode,
        "cassette_mode": args.cassette_mode,
        "prompt": prompt_version(),
        "harness": harness(),
        "commit": commit(),
        "limits": limits(),
        "prices": {"input": args.price_in, "output": args.price_out},
    }


async def replay(cases, args):
    with tempfile.TemporaryDirectory() as folder:
        previous = os.environ.get("SNAPSHOT_ROOT")
        if args.mode == "tools":
            os.environ["SNAPSHOT_ROOT"] = folder
        try:
            return [await review_case(case, args, Path(folder)) for case in cases]
        finally:
            if args.mode == "tools":
                os.environ.pop("SNAPSHOT_ROOT", None)
                if previous is not None:
                    os.environ["SNAPSHOT_ROOT"] = previous


def parser():
    p = argparse.ArgumentParser(description="Replay labeled PRs through the reviewer and score the findings.")
    p.add_argument("--cases", default=str(ROOT / "evals" / "cases"))
    p.add_argument("--case", action="append", default=[], help="case id, repeatable")
    p.add_argument("--split", choices=["all", "dev", "heldout"], default="all")
    p.add_argument("--mode", choices=["diff", "tools"], default="diff")
    p.add_argument("--model", default=Settings.load().model)
    p.add_argument("--cassettes", help="cassette directory for record and replay")
    p.add_argument("--cassette-mode", choices=["live", "record", "replay"], default="replay")
    p.add_argument("--adjudications", default=str(ROOT / "evals" / "adjudications.json"))
    p.add_argument("--out", default=str(ROOT / "evals" / "results" / "latest.json"))
    p.add_argument("--price-in", type=float, default=0.25, help="USD per million input tokens")
    p.add_argument("--price-out", type=float, default=2.0, help="USD per million output tokens")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    if args.cassette_mode != "live" and not args.cassettes:
        raise SystemExit("--cassettes is required to record or replay")
    cases, digest = load(args.cases, args.case, args.split)
    results = asyncio.run(replay(cases, args))
    report = grade.regrade({"pins": pins(args, cases, digest), "cases": results}, grade.adjudications(args.adjudications))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(grade.table(report["metrics"]))
    for result in results:
        if result["error"]:
            print(f"error {result['id']}: {result['error']}")
    print(f"wrote {out}")
    return report


if __name__ == "__main__":
    main()
