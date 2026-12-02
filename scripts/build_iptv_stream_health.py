#!/usr/bin/env python3
"""Assemble the per-country audit into the provider's stream-health report.

Usage: build_iptv_stream_health.py --countries <dir> --out <stream-health.yml>
                                    [--summary]

``audit_iptv_countries.py`` writes one ``<CC>.yml`` per country; this merges
their dead streams into the single ``stream-health.yml`` the playlist generator
and the host refresh consume, and prints the per-country totals (dead channels,
language mismatches, duplicates) with ``--summary``.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sys

import urllib.parse

import yaml

YTDLP_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")


def is_ytdlp(url):
    host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    return any(host == value or host.endswith("." + value)
               for value in YTDLP_HOSTS)


def load_countries(directory):
    reports = []
    for path in sorted(glob.glob(os.path.join(directory, "*.yml"))):
        name = os.path.basename(path)
        if name == "index.yml":
            continue
        with open(path, encoding="utf-8") as handle:
            report = yaml.safe_load(handle) or {}
        if report.get("country"):
            reports.append(report)
    return reports


def build_health(reports):
    """One dead_streams entry per (tvg_id, url), carrying its failing layer."""
    seen = set()
    rows = []
    probed = 0
    generated = ""
    for report in reports:
        probed += int(report.get("sources") or 0)
        generated = max(generated, str(report.get("generated_at") or ""))
        for row in report.get("dead_streams") or []:
            if is_ytdlp(row.get("url")):
                continue
            key = (row.get("tvg_id"), row.get("url"))
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "tvg_id": row.get("tvg_id", ""),
                "url": row.get("url", ""),
                "error": row.get("error", ""),
                "checked_at": report.get("generated_at", ""),
            })
    return {"generated_at": generated, "probed": probed, "dead_streams": rows}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--countries", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args(argv)

    reports = load_countries(args.countries)
    health = build_health(reports)
    header = ("# Generated from the per-country audit - do not edit by hand.\n"
              "# One entry per dead URL; the playlist build drops it and keeps the\n"
              "# channel's other sources.\n")
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(header)
        yaml.safe_dump(health, handle, allow_unicode=True, sort_keys=False)
    if args.summary:
        summary = [{
            "country": report["country"],
            "channels": report.get("channels", 0),
            "dead_channels": len(report.get("dead_channels") or []),
            "dead_streams": len(report.get("dead_streams") or []),
            "language_mismatches": len(report.get("language_mismatches") or []),
            "duplicates": len(report.get("duplicates") or []),
        } for report in reports]
        print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
