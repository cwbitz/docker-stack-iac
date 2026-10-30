#!/usr/bin/env python3
"""Check that every pushed series is sampled fast enough for the dashboards.

Grafana derives ``$__rate_interval`` from the Prometheus datasource's declared
``timeInterval`` (``max($__interval + interval, 4 * interval)``), and a PromQL
range function needs at least two samples inside that window. A series sampled
slower than the window therefore plots as "No data" on every panel built on
``rate()``, even though the exporter is up and Prometheus holds the series: an
Alloy agent that scrapes at its own default 60s into a stack that declares 15s
leaves a 60s window holding a single sample.

This measures the real cadence of every ``node-exporter``/``crowdsec`` instance,
straight from Prometheus (``count_over_time(up[<window>])``), and compares it
with the declared interval:

* ``ok``   - at or below the declared interval (the cadence the dashboards expect)
* ``warn`` - slower, up to ``--max-factor`` times the interval: a 4x rate window
  still holds two samples there, so the panels plot but lose resolution
* ``fail`` - slower than that: the rate panels are empty

An instance that stopped pushing has no series in the window and drops out of the
report: availability is the ``up`` alert's job, not this check's.

Standard library only. Usage:
``check_scrape_cadence.py [--url URL] [--interval 15s] [--window 5m] [--max-factor 2]``
Exit codes: 0 nothing to fix, 1 cadence drift, 2 the API could not be queried.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

JOBS = "node-exporter|crowdsec"
DURATION_RE = re.compile(r"^(\d+(?:\.\d+)?)(ms|s|m|h|d)$")
DURATION_SECONDS = {"ms": 0.001, "s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}


class ApiError(RuntimeError):
    """The Prometheus HTTP API could not be queried."""


def parse_duration(text: str) -> float:
    """Return a Prometheus duration (``15s``, ``5m``, ``1h``) in seconds."""
    match = DURATION_RE.match(text.strip())
    if not match:
        raise ValueError(f"not a Prometheus duration: {text!r}")
    return float(match.group(1)) * DURATION_SECONDS[match.group(2)]


def api(url: str, path: str, params: dict[str, list[str]], timeout: float) -> object:
    """GET a Prometheus API endpoint and return its ``data`` field."""
    query = urllib.parse.urlencode(params, doseq=True)
    target = f"{url.rstrip('/')}{path}"
    if query:
        target = f"{target}?{query}"
    try:
        with urllib.request.urlopen(target, timeout=timeout) as response:
            payload = json.load(response)
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise ApiError(f"{target}: {error}") from error
    if payload.get("status") != "success":
        raise ApiError(f"{target}: {payload.get('errorType') or 'error'}: {payload.get('error') or payload}")
    return payload.get("data")


def sample_counts(url: str, window: str, timeout: float) -> dict[str, float]:
    """Samples per instance inside ``window``, from the largest series seen."""
    data = api(url, "/api/v1/query", {"query": f'count_over_time(up{{job=~"{JOBS}"}}[{window}])'}, timeout)
    counts: dict[str, float] = {}
    for series in (data or {}).get("result", []):
        instance = series["metric"].get("instance", "<unlabelled>")
        try:
            count = float(series["value"][1])
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        counts[instance] = max(counts.get(instance, 0.0), count)
    return counts


def classify(cadence: float, interval: float, max_factor: float) -> str:
    if cadence <= interval:
        return "ok"
    if cadence <= interval * max_factor:
        return "warn"
    return "FAIL"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Check the scrape cadence of every pushed exporter series.")
    parser.add_argument("--url", default=os.environ.get("PROMETHEUS_URL", "http://localhost:9090"))
    parser.add_argument("--interval", default="15s", help="declared Prometheus datasource interval")
    parser.add_argument("--window", default="5m", help="measurement window")
    parser.add_argument("--max-factor", type=float, default=2.0)
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args(argv)

    try:
        interval = parse_duration(args.interval)
        window = parse_duration(args.window)
    except ValueError as error:
        print(f"check_scrape_cadence: {error}", file=sys.stderr)
        return 2
    if interval <= 0 or window <= 0:
        print("check_scrape_cadence: --interval and --window must be positive", file=sys.stderr)
        return 2

    try:
        counts = sample_counts(args.url, args.window, args.timeout)
    except ApiError as error:
        print(f"check_scrape_cadence: cannot query the Prometheus API: {error}", file=sys.stderr)
        return 2
    if not counts:
        print(
            f"check_scrape_cadence: no node-exporter/crowdsec series in the last {args.window}: "
            "is the stack up, the URL right and the agents pushing?",
            file=sys.stderr,
        )
        return 2

    threshold = interval * args.max_factor
    rows: list[tuple[str, str, str]] = []
    for instance in sorted(counts):
        cadence = window / counts[instance]
        rows.append((instance, f"{cadence:.1f}s", classify(cadence, interval, args.max_factor)))

    width = max((len(row[0]) for row in rows), default=8)
    print(
        f"check_scrape_cadence: declared {args.interval} (rate window {4 * interval:.0f}s), "
        f"measured over {args.window}"
    )
    for instance, cadence, status in rows:
        print(f"  {instance:<{width}}  {cadence:>7}  {status}")

    slow = [row for row in rows if row[2] == "FAIL"]
    if slow:
        print(
            f"check_scrape_cadence: {len(slow)} instance(s) sampled slower than "
            f"{threshold:.0f}s, so their rate() panels stay empty: "
            + ", ".join(row[0] for row in slow),
            file=sys.stderr,
        )
        print(
            "check_scrape_cadence: fix the Alloy scrape interval in the project that owns each "
            "instance and deploy its monitoring role.",
            file=sys.stderr,
        )
        return 1
    print(f"check_scrape_cadence: OK ({len(rows)} instance(s), none slower than {threshold:.0f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
