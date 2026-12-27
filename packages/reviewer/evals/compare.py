"""Compare two replay reports case by case and in aggregate."""
import argparse
import json
from pathlib import Path

from evals import ROOT, grade

NOISE = ("incorrect", "unadjudicated")


def noise(result):
    return [f for f in result["grade"]["findings"] if f["verdict"] in NOISE]


def cell(result):
    if result is None:
        return "-"
    if result["error"]:
        return "error"
    found, total = len(result["grade"]["found"]), len(result["defects"])
    wrong = sum(f["verdict"] == "incorrect" for f in result["grade"]["findings"])
    unknown = sum(f["verdict"] == "unadjudicated" for f in result["grade"]["findings"])
    return f"{found}/{total} fp {wrong}" + (f" ?{unknown}" if unknown else "")


def columns(rows):
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return ["  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows]


def compare(a, b, examples=5):
    lines = []
    pins = [{**(r["pins"].get("harness") or {}), **r["pins"]} for r in (a, b)]
    for key in ("agent", "symphony-core", "symphony-harness", "suite", "model", "mode", "prompt", "commit", "limits", "prices"):
        if pins[0].get(key) != pins[1].get(key):
            left, right = (json.dumps(p.get(key))[:60] for p in pins)
            lines.append(f"{key}: {left} -> {right}")
    if a["pins"]["suite"] != b["pins"]["suite"]:
        lines.append("warning: the reports replay different cases; compare only shared ids")
    left = {r["id"]: r for r in a["cases"]}
    right = {r["id"]: r for r in b["cases"]}
    ids = list(left) + [i for i in right if i not in left]
    rows = [["case", "source", "A", "B"]]
    rows += [[i, (left.get(i) or right[i])["source"], cell(left.get(i)), cell(right.get(i))] for i in ids]
    lines += ["", "Per case (defects found, adjudicated false positives, ?unadjudicated)", *columns(rows)]
    shared = [i for i in ids if i in left and i in right]
    groups = {"New catches in B": [], "Missed by B, caught by A": [], "Missed by both": []}
    for i in shared:
        causes = {d["id"]: d.get("root_cause") or "" for d in right[i]["defects"]}
        before, after = set(left[i]["grade"]["found"]), set(right[i]["grade"]["found"])
        for defect in causes:
            group = ("New catches in B" if defect in after - before else
                     "Missed by B, caught by A" if defect in before - after else
                     "Missed by both" if defect not in before | after else None)
            if group:
                groups[group].append(f"- {i} {defect}: {causes[defect]}")
    for title, items in groups.items():
        lines += ["", f"{title} ({len(items)})", *items]
    for name, report in (("A", left), ("B", right)):
        found = [(i, f, r) for i, r in report.items() for f in noise(r)]
        found.sort(key=lambda x: x[1]["verdict"] != "incorrect")
        lines += ["", f"Noise in {name} ({len(found)})"]
        for i, f, r in found[:examples]:
            body = next((x["body"] for x in r["findings"] if (x["path"], x["line"]) == (f["path"], f["line"])), "")
            lines.append(f"- {i} {f['path']}:{f['line']} {f['verdict']}: {' '.join(body.split())[:160]}")
    rows = [["metric", "A", "B", "delta"]]
    for key, label, kind in grade.COLUMNS:
        x, y = a["metrics"]["overall"][key], b["metrics"]["overall"][key]
        delta = "-" if x is None or y is None else ("+" if y >= x else "-") + grade.show(abs(y - x), kind)
        rows.append([label, grade.show(x, kind), grade.show(y, kind), delta])
    for key in ("reviewed", "defects", "found", "findings", "unadjudicated", "errors"):
        x, y = a["metrics"]["overall"][key], b["metrics"]["overall"][key]
        rows.append([key, str(x), str(y), f"{y - x:+d}"])
    lines += ["", "Aggregate", *columns(rows)]
    for source in sorted(set(a["metrics"]["by_source"]) | set(b["metrics"]["by_source"])):
        groups = [(n, r["metrics"]["by_source"][source]) for n, r in (("A", a), ("B", b))
                  if source in r["metrics"]["by_source"]]
        lines += ["", f"Dataset {source}", grade.grid(groups, "report")]
    return "\n".join(lines).strip()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Compare two replay reports.")
    parser.add_argument("a")
    parser.add_argument("b")
    parser.add_argument("--adjudications", default=str(ROOT / "evals" / "adjudications.json"))
    parser.add_argument("--examples", type=int, default=5)
    args = parser.parse_args(argv)
    verdicts = grade.adjudications(args.adjudications)
    a, b = (grade.regrade(json.loads(Path(p).read_text()), verdicts) for p in (args.a, args.b))
    print(compare(a, b, args.examples))


if __name__ == "__main__":
    main()
