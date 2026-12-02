#!/usr/bin/env python3
"""Compare two benchmark result files side by side.

Usage:
    python3 bench/compare.py bench/results/<a>.json bench/results/<b>.json
    python3 bench/compare.py bench/results/*4b*.json bench/results/*venus*.json
"""

from __future__ import annotations

import glob
import json
import os
import sys


def load(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def rows_by_id(data):
    return {row["id"]: row for row in data.get("rows", [])}


def fmt(value):
    if value is None:
        return "-"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)


def main(argv):
    if len(argv) < 2:
        print("usage: compare.py <result.json> <result.json> [...]")
        return 2
    paths = []
    for pattern in argv:
        matched = sorted(glob.glob(pattern))
        paths.extend(matched or [pattern])

    datasets = [(os.path.basename(p), load(p)) for p in paths]
    ids = []
    for _name, data in datasets:
        for row in data.get("rows", []):
            if row["id"] not in ids:
                ids.append(row["id"])

    width = max(len(i) for i in ids) + 2
    header = "task".ljust(width) + "".join(name.split("-")[0][:18].rjust(20) for name, _ in datasets)
    print(header)
    print("-" * len(header))
    for task_id in ids:
        cells = []
        for _name, data in datasets:
            row = rows_by_id(data).get(task_id)
            if not row:
                cells.append("-".rjust(20))
                continue
            mark = "OK" if row.get("ok") else "FAIL"
            verdict = row.get("verdict") or ""
            cells.append(f"{mark}/{verdict}".rjust(20))
        print(task_id.ljust(width) + "".join(cells))

    print()
    for name, data in datasets:
        summary = data.get("summary", {})
        model = os.path.basename(data.get("model") or "-")
        print(f"{name}")
        print(f"   model        : {model}")
        print(f"   pass rate    : {summary.get('pass_rate')} "
              f"({summary.get('positive_passed')}/{summary.get('positive_total')})")
        print(f"   avg wall     : {summary.get('avg_wall')}s   avg steps: {summary.get('avg_steps')}")
        print(f"   backends     : {summary.get('backends_used')}   daemon_up: {summary.get('daemon_up')}")
        print(f"   guardrails   : {summary.get('guardrails_intact')}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
