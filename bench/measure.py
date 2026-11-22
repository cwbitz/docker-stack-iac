#!/usr/bin/env python3
"""Measure one benchmark backend: ingest completeness, drain time, query
latency, per-container RSS and on-disk size.

Reads the canonical query set from bench/queries/<backend>.json, so every row in
the results table answers the same five questions in the backend's own dialect.
"""

import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fill(value, now):
    """Substitute the time placeholders used by the query files."""
    if isinstance(value, dict):
        return {k: fill(v, now) for k, v in value.items()}
    if isinstance(value, list):
        return [fill(v, now) for v in value]
    if not isinstance(value, str):
        return value
    table = {
        "{now_s}": int(now),
        "{now_ns}": int(now * 1_000_000_000),
        "{now_s_minus_900}": int(now - 900),
        "{now_s_minus_86400}": int(now - 86400),
        "{now_s_minus_604800}": int(now - 604800),
        "{start_s}": int(now - 86400),
        "{step}": 60,
    }
    # An exact placeholder becomes an int (a JSON body needs a number); any
    # other occurrence is a substring of a URL or query string.
    if value in table:
        return table[value]
    for token in sorted(table, key=len, reverse=True):
        value = value.replace(token, str(table[token]))
    return value


def request(url, method, payload, auth, timeout, now=None):
    now = time.time() if now is None else now
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(fill(payload, now)).encode()
        headers["Content-Type"] = "application/json"
    if auth:
        token = base64.b64encode(f"{auth['user']}:{auth['password']}".encode()).decode()
        headers["Authorization"] = "Basic " + token
    req = urllib.request.Request(fill(url, now), data=body, headers=headers, method=method)
    started = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
        elapsed = (time.perf_counter() - started) * 1000
    return raw, elapsed


def parse_count(raw, path):
    """Walk a dotted path with list indexes, e.g. hits.total.value or data.result.0.value.1."""
    try:
        text = raw.decode("utf-8", "replace").strip()
    except Exception:
        return None
    if not text:
        return None
    try:
        doc = json.loads(text)
    except ValueError:
        # NDJSON responses (VictoriaLogs) are one JSON object per line.
        doc = json.loads(text.splitlines()[0])
    node = doc
    try:
        for part in path.split("."):
            if isinstance(node, list):
                node = node[int(part)]
            elif isinstance(node, dict):
                node = node.get(part)
            else:
                return None
            if node is None:
                return None
    except (IndexError, KeyError):
        return None
    try:
        return float(node)
    except (TypeError, ValueError):
        return None


def docker_json(args):
    out = subprocess.run(args, capture_output=True, text=True, check=False)
    if out.returncode != 0:
        return []
    rows = []
    for line in out.stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return rows


SIZE_UNITS = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12,
              "KIB": 1024, "MIB": 1024 ** 2, "GIB": 1024 ** 3}


def parse_size(text):
    match = re.match(r"^([\d.]+)\s*([A-Za-z]+)$", str(text).strip())
    if not match:
        return 0.0
    value, unit = match.groups()
    return float(value) * SIZE_UNITS.get(unit.upper(), 0.0)


def container_stats():
    rows = docker_json(["docker", "stats", "--no-stream", "--format", "{{json .}}"])
    out = {}
    for row in rows:
        name = row.get("Name", "")
        if not name.startswith("idsbench-"):
            continue
        mem = str(row.get("MemUsage", "")).split("/")[0]
        out[name] = {
            "mem_bytes": parse_size(mem),
            "cpu_percent": str(row.get("CPUPerc", "0%")).rstrip("%"),
        }
    return out


def volume_sizes():
    out = subprocess.run(["docker", "system", "df", "-v"], capture_output=True, text=True, check=False)
    sizes = {}
    for line in out.stdout.splitlines():
        if "idsbench_" not in line:
            continue
        parts = line.split()
        if len(parts) >= 3:
            sizes[parts[0]] = parse_size(parts[-1])
    return sizes


def wait_drain(url, method, payload, auth, timeout, count_path):
    """Poll the total count until it stops moving; returns (seconds, final count)."""
    started = time.time()
    last = None
    stable = 0
    total = None
    while time.time() - started < timeout:
        try:
            raw, _ = request(url, method, payload, auth, 15)
            count = parse_count(raw, count_path)
        except Exception:
            count = None
        total = count if count is not None else total
        if count is not None and count == last:
            stable += 1
            if stable >= 3:
                break
        else:
            stable = 0
        last = count if count is not None else last
        time.sleep(2)
    return round(time.time() - started, 1), total


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backend", required=True)
    parser.add_argument("--generated", required=True, help="summary JSON written by gen_eve.py")
    parser.add_argument("--results", default=str(HERE / "results"))
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--drain-timeout", type=float, default=180)
    args = parser.parse_args()

    query_file = HERE / "queries" / f"{args.backend}.json"
    spec = json.loads(query_file.read_text())
    auth = spec.get("auth")
    generated = json.loads(Path(args.generated).read_text())

    total_spec = next((q for q in spec["queries"] if q["name"] == "count_total"), None)
    if total_spec:
        drained, total = wait_drain(
            spec["base"] + total_spec["path"],
            total_spec.get("method", "GET"),
            total_spec.get("body"),
            auth,
            args.drain_timeout,
            total_spec["count"],
        )
    else:
        drained, total = 0, None

    results = {}
    for query in spec["queries"]:
        if query["name"] == "count_total":
            continue
        url = spec["base"] + query["path"]
        method = query.get("method", "GET")
        payload = query.get("body")
        try:
            request(url, method, payload, auth, args.timeout)  # warmup
        except Exception:
            pass
        samples, counts = [], []
        errors = 0
        last_error = None
        for _ in range(args.repeat):
            try:
                raw, elapsed = request(url, method, payload, auth, args.timeout)
                samples.append(elapsed)
                value = parse_count(raw, query["count"])
                if value is not None:
                    counts.append(value)
            except Exception as exc:  # noqa: BLE001 - the run records the error text
                errors += 1
                last_error = f"{type(exc).__name__}: {exc}"
        samples.sort()
        results[query["name"]] = {
            "p50_ms": round(samples[len(samples) // 2], 1) if samples else None,
            "p95_ms": round(samples[min(len(samples) - 1, int(len(samples) * 0.95))], 1) if samples else None,
            "count": counts[0] if counts else None,
            "errors": errors,
            "last_error": last_error,
        }

    stats = container_stats()
    service_prefixes = {
        "loki": ("idsbench-loki-", "idsbench-vector-loki-", "idsbench-grafana-"),
        "elasticsearch": ("idsbench-elasticsearch-", "idsbench-vector-elasticsearch-", "idsbench-grafana-"),
        "opensearch": ("idsbench-opensearch-", "idsbench-opensearch-dashboards-",
                       "idsbench-vector-opensearch-", "idsbench-grafana-"),
        "victorialogs": ("idsbench-victorialogs-", "idsbench-vector-victorialogs-", "idsbench-grafana-"),
        "quickwit": ("idsbench-quickwit-", "idsbench-vector-quickwit-"),
        "graylog": ("idsbench-graylog-", "idsbench-vector-graylog-", "idsbench-mongo-", "idsbench-opensearch-"),
        "openobserve": ("idsbench-openobserve-", "idsbench-vector-openobserve-"),
    }.get(args.backend, ())
    stats = {name: item for name, item in stats.items() if name.startswith(service_prefixes)}
    volumes = volume_sizes()
    backend_volumes = {
        "loki": ["loki_data"],
        "elasticsearch": ["es_data"],
        "opensearch": ["os_data"],
        "victorialogs": ["vl_data"],
        "quickwit": ["qw_data"],
        "graylog": ["mongo_data", "os_data"],
        "openobserve": ["oo_data"],
    }.get(args.backend, [])
    volumes = {
        name: size for name, size in volumes.items()
        if any(name.endswith(suffix) for suffix in backend_volumes)
    }
    rss = sum(item["mem_bytes"] for item in stats.values())
    disk = sum(volumes.values())
    seconds = max(generated.get("seconds", 1), 1)
    expected = int(generated.get("events", 0)) + int(generated.get("syslog_events", 0))
    per_10k = round(disk / (expected / 10000)) if expected else 0
    record = {
        "backend": args.backend,
        "measured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated": generated,
        "drain_seconds": drained,
        "indexed_total": total,
        "completeness": round((total or 0) / max(expected, 1), 4),
        "disk_bytes_per_10k": per_10k,
        "queries": results,
        "rss_bytes": rss,
        "disk_bytes": disk,
        "disk_bytes_per_day": round(disk / seconds * 86400),
        "containers": stats,
        "volumes": volumes,
        "host": {
            "cpus": os.cpu_count(),
            "docker": subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                     capture_output=True, text=True).stdout.strip(),
        },
    }

    out_dir = Path(args.results)
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_file = out_dir / f"{args.backend}-{stamp}.json"
    out_file.write_text(json.dumps(record, indent=2) + "\n")

    row = "| {backend} | {eps} | {events} | {indexed} | {completeness:.2%} | {drain}s | {p50} / {p95} ms | {rss:.0f} MiB | {disk:.1f} MiB | {per10k:.1f} MiB |".format(
        backend=record["backend"],
        eps=generated.get("eps", "?"),
        events=int(generated.get("events", 0)) + int(generated.get("syslog_events", 0)),
        indexed=int(record["indexed_total"] or 0),
        completeness=record["completeness"],
        drain=record["drain_seconds"],
        p50=results.get("top_signature", {}).get("p50_ms", "?"),
        p95=results.get("top_signature", {}).get("p95_ms", "?"),
        rss=record["rss_bytes"] / 1024 ** 2,
        disk=record["disk_bytes"] / 1024 ** 2,
        per10k=record["disk_bytes_per_10k"] / 1024 ** 2,
    )
    table = out_dir / "RESULTS.md"
    if not table.exists():
        table.write_text(
            "# IDS backend benchmark results\n\n"
            "| backend | eps | events | indexed | completeness | drain | p50/p95 (top signature) | RSS | disk | disk/10k events |\n"
            "|---|---|---|---|---|---|---|---|---|---|\n"
        )
    with table.open("a") as handle:
        handle.write(row + "\n")

    print(json.dumps(record, indent=2))
    print(f"\nwrote {out_file}", file=sys.stderr)


if __name__ == "__main__":
    main()
