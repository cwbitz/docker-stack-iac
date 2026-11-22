#!/usr/bin/env python3
"""Aggregate bench/results/*.json into one comparison table (latest run per backend)."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
RESULTS = HERE / "results"

COLUMNS = [
    ("backend", "Backend", "{}"),
    ("eps", "eps", "{:.0f}"),
    ("events", "events", "{}"),
    ("completeness", "indexed", "{:.1%}"),
    ("drain_seconds", "drain (s)", "{:.0f}"),
    ("rss", "RSS (MiB)", "{:.0f}"),
    ("disk_per_10k", "disk/10k (MiB)", "{:.1f}"),
    ("p95_top", "p95 top-sig (ms)", "{:.0f}"),
    ("p95_ioc", "p95 IOC (ms)", "{:.0f}"),
    ("p95_corr", "p95 corr (ms)", "{:.0f}"),
    ("errors", "query errors", "{}"),
]


def latest():
    runs = {}
    for path in sorted(RESULTS.glob("*.json")):
        if path.name.startswith("generated"):
            continue
        record = json.loads(path.read_text())
        runs[record["backend"]] = record
    return runs


def row(record):
    q = record.get("queries", {})
    values = {
        "backend": record["backend"],
        "eps": record.get("generated", {}).get("eps", 0),
        "events": record.get("generated", {}).get("events", 0),
        "completeness": record.get("completeness", 0),
        "drain_seconds": record.get("drain_seconds", 0),
        "rss": record.get("rss_bytes", 0) / 1024 ** 2,
        "disk_per_10k": record.get("disk_bytes_per_10k", 0) / 1024 ** 2,
        "p95_top": q.get("top_signature", {}).get("p95_ms") or 0,
        "p95_ioc": q.get("ioc_text", {}).get("p95_ms") or 0,
        "p95_corr": q.get("ioc_correlation", {}).get("p95_ms") or 0,
        "errors": sum(item.get("errors", 0) for item in q.values()),
    }
    return values


def main():
    runs = latest()
    if not runs:
        print("no results yet", file=sys.stderr)
        return 1
    header = "| " + " | ".join(label for _, label, _ in COLUMNS) + " |"
    divider = "|" + "|".join("---" for _ in COLUMNS) + "|"
    print(header)
    print(divider)
    for backend in sorted(runs):
        values = row(runs[backend])
        cells = []
        for key, _, fmt in COLUMNS:
            try:
                cells.append(fmt.format(values[key]))
            except (ValueError, TypeError):
                cells.append(str(values[key]))
        print("| " + " | ".join(cells) + " |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
