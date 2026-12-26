"""Report completion and paired quality from the benchmark's visual.py JSON."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
from statistics import mean

CATEGORIES = ("wrong notes", "note length", "everything else")


def summary(rows, tools=()):
    runs = defaultdict(dict)
    for key, score in rows.items():
        name, case = key.rsplit("/", 1)
        if not tools or name in tools:
            runs[name][case] = score
    if not runs or set(tools) - runs.keys():
        raise ValueError("No rows for one or more requested result sets.")
    completed = {
        name: {case for case, score in cases.items() if not score.get("failed")}
        for name, cases in runs.items()
    }
    paired = set.intersection(*completed.values())
    for name, cases in sorted(runs.items()):
        done = completed[name]
        failed = sorted(cases.keys() - done)
        yield f"{name}    {len(done)}/{len(cases)} complete    failed {', '.join(failed) or 'none'}"
        for label, group in (("All inputs", cases), ("Completed", done), ("Paired", paired)):
            if not group:
                yield f"  {label:10}  no cases"
                continue
            scores = [cases[case] for case in group]
            rates = [mean(s[key]["rate"] for s in scores) for key in CATEGORIES]
            perfect = sum(s["perfect_measures"] for s in scores)
            total = sum(s["measures"] for s in scores)
            yield (f"  {label:10}  {perfect}/{total} perfect measures    "
                   f"pitch {rates[0]:.3%}    length {rates[1]:.3%}    other {rates[2]:.3%}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("tools", nargs="*", help="optional result set names to compare")
    args = parser.parse_args()
    try:
        for line in summary(json.loads(args.report.read_text(encoding="utf8")), args.tools):
            print(line)
    except (OSError, KeyError, ValueError) as exc:
        parser.error(str(exc))
