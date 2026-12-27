"""Score replayed findings against labeled defects and human adjudications."""
import argparse
import json
import statistics
from collections import Counter
from pathlib import Path

from evals import ROOT

WINDOW = 2
VERDICTS = ("correct", "incorrect")


def adjudications(path):
    if not path or not Path(path).exists():
        return {}
    table = {}
    for item in json.loads(Path(path).read_text()):
        if item["verdict"] not in VERDICTS:
            raise ValueError(f"Unknown verdict {item['verdict']!r}")
        table[item["case"], item["path"], item["line"]] = item["verdict"]
    return table


def hits(finding, defect):
    if finding["path"] != defect["path"] or finding.get("side", "RIGHT") != defect.get("side", "RIGHT"):
        return False
    end = finding["line"]
    start = finding.get("start_line")
    start = min(start, end) if type(start) is int else end
    return any(start - WINDOW <= n <= end + WINDOW for n in defect["lines"])


def grade(result, verdicts=None):
    verdicts = verdicts or {}
    found = []
    graded = []
    for finding in result["findings"]:
        defects = [d["id"] for d in result["defects"] if hits(finding, d)]
        fresh = [d for d in defects if d not in found]
        if fresh:
            found.append(fresh[0])
            verdict, defect = "matched", fresh[0]
        elif defects:
            verdict, defect = "duplicate", defects[0]
        else:
            key = result["id"], finding["path"], finding["line"]
            repeated = any(hits(finding, wrong) for wrong in result.get("false_alarms", []))
            verdict, defect = verdicts.get(key, "incorrect" if repeated else "unadjudicated"), None
        graded.append(dict(path=finding["path"], line=finding["line"], verdict=verdict, defect=defect))
    missed = [d["id"] for d in result["defects"] if d["id"] not in found]
    return {"findings": graded, "found": found, "missed": missed}


def ratio(a, b):
    return round(a / b, 4) if b else None


def summarize(results):
    reviewed = [r for r in results if not r.get("error")]
    counts = Counter(f["verdict"] for r in reviewed for f in r["grade"]["findings"])
    correct = counts["matched"] + counts["correct"]
    adjudicated = correct + counts["incorrect"]
    defects = sum(len(r["defects"]) for r in results)
    found = sum(len(r["grade"]["found"]) for r in reviewed)
    published = sum(counts.values())
    latency = [r["latency"] for r in reviewed if r.get("latency") is not None]
    return {
        "precision": ratio(correct, adjudicated),
        "recall": ratio(found, defects),
        "false_positives_per_pr": ratio(counts["incorrect"], len(reviewed)),
        "duplicate_rate": ratio(counts["duplicate"], published),
        "median_latency": round(statistics.median(latency), 3) if latency else None,
        "average_cost": ratio(sum(r.get("cost") or 0 for r in results), len(reviewed)),
        "cases": len(results),
        "reviewed": len(reviewed),
        "errors": len(results) - len(reviewed),
        "clean": sum(not r["defects"] for r in results),
        "defects": defects,
        "found": found,
        "findings": published,
        "adjudicated": adjudicated,
        "incorrect": counts["incorrect"],
        "duplicates": counts["duplicate"],
        "unadjudicated": counts["unadjudicated"],
    }


def metrics(results):
    sources = sorted({r["source"] for r in results})
    return {
        "overall": summarize(results),
        "by_source": {s: summarize([r for r in results if r["source"] == s]) for s in sources},
    }


def regrade(report, verdicts):
    for result in report["cases"]:
        result["grade"] = grade(result, verdicts)
    report["metrics"] = metrics(report["cases"])
    return report


def show(value, kind):
    if value is None:
        return "-"
    return {"%": f"{value:.0%}", "s": f"{value:.1f}s", "$": f"${value:.3f}"}.get(kind, f"{value:.2f}")


COLUMNS = [
    ("precision", "precision", "%"),
    ("recall", "recall", "%"),
    ("false_positives_per_pr", "fp/pr", ""),
    ("duplicate_rate", "dup", "%"),
    ("median_latency", "p50", "s"),
    ("average_cost", "cost/pr", "$"),
]


def table(summary):
    return grid([("overall", summary["overall"]), *summary["by_source"].items()])


def grid(groups, label="dataset"):
    rows = [[label, *[c[1] for c in COLUMNS], "prs", "defects", "unadjudicated", "errors"]]
    for name, m in groups:
        rows.append([name, *[show(m[k], kind) for k, _, kind in COLUMNS],
                     f"{m['reviewed']} ({m['clean']} clean)", f"{m['found']}/{m['defects']}",
                     str(m["unadjudicated"]), str(m["errors"])])
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Regrade a replay report with current adjudications.")
    parser.add_argument("report")
    parser.add_argument("--adjudications", default=str(ROOT / "evals" / "adjudications.json"))
    parser.add_argument("--write", action="store_true", help="save the regraded report")
    args = parser.parse_args(argv)
    report = regrade(json.loads(Path(args.report).read_text()), adjudications(args.adjudications))
    if args.write:
        Path(args.report).write_text(json.dumps(report, indent=1, ensure_ascii=False))
    print(table(report["metrics"]))


if __name__ == "__main__":
    main()
