#!/usr/bin/env python3
"""Audit each country's channels at the source level, A to Z.

Usage: audit_iptv_countries.py --metadata <metadata.yml> --out-dir <dir>
                               [--country US,DE] [--referer-map <referers.yml>]
                               [--timeout 8] [--workers 16]
                               [--max-seconds 900] [--insecure]

Every source of every channel is probed past the manifest (variant, first
segment). A channel whose sources all fail is reported as dead; a channel whose
manifest advertises audio renditions that do not include the catalog language is
reported as a language mismatch; two entries with the same display name in the
same country are reported as duplicates.

Writes one ``<CC>.yml`` per country plus ``index.yml`` with the per-country
counts. The per-country files are evidence for the manual review; nothing is
changed by this script.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import re
import sys
from datetime import datetime, timezone

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audit_iptv_streams as audit  # noqa: E402
import build_iptv_playlists as playlists  # noqa: E402

TWO_TO_THREE = {"en": "eng", "es": "spa", "pt": "por", "fr": "fra", "de": "deu",
                "it": "ita", "ru": "rus", "ar": "ara", "zh": "zho", "ja": "jpn",
                "ko": "kor", "hi": "hin", "tr": "tur", "nl": "nld", "pl": "pol",
                "uk": "ukr", "sv": "swe", "no": "nor", "da": "dan", "fi": "fin"}
LABEL = re.compile(r"^\[[A-Z]{2}\]\s*")


def iso3(code: str) -> str:
    text = str(code or "").strip().lower()
    return TWO_TO_THREE.get(text, text)


def display_name(entry: dict) -> str:
    return LABEL.sub("", str(entry.get("name") or "")).strip()


def duplicates(entries: list[dict]) -> list[dict]:
    groups = collections.defaultdict(list)
    for entry in entries:
        name = display_name(entry)
        tvg_id = str(entry.get("tvg_id") or "").strip()
        if name and tvg_id:
            groups[name.casefold()].append(tvg_id)
    return [{"name": name, "tvg_ids": sorted(ids)}
            for name, ids in sorted(groups.items()) if len(ids) > 1]


def audit_country(code, entries, referer_map, args, now):
    targets = audit.stream_targets(entries, all_streams=True)
    info = audit.probe_urls_info(
        [url for _, url in targets], referer_map, args.workers, args.timeout,
        args.max_seconds, args.insecure, args.max_bytes)
    by_channel = collections.defaultdict(list)
    for tvg_id, url in targets:
        by_channel[tvg_id].append((url, info.get(url, {"reason": "unprobed",
                                                        "audio": []})))
    dead_streams, dead_channels = [], []
    mismatches, untagged = [], []
    for entry in entries:
        tvg_id = str(entry.get("tvg_id") or "").strip()
        sources = by_channel.get(tvg_id) or []
        healthy = [(url, data) for url, data in sources if not data["reason"]]
        if not sources or not healthy:
            dead_channels.append(tvg_id)
            continue
        expected = iso3((entry.get("languages") or [""])[0])
        for url, data in healthy:
            audio = [iso3(item) for item in data.get("audio") or []]
            if not expected:
                continue
            if not audio:
                untagged.append({"tvg_id": tvg_id, "name": display_name(entry),
                                 "expected": expected, "url": url})
            elif expected not in audio:
                mismatches.append({"tvg_id": tvg_id,
                                   "name": display_name(entry),
                                   "expected": expected, "audio": audio,
                                   "url": url})
    for tvg_id, url in targets:
        reason = info.get(url, {"reason": "unprobed"})["reason"]
        if reason:
            dead_streams.append({"tvg_id": tvg_id, "url": url, "error": reason})
    return {
        "country": code,
        "generated_at": now,
        "channels": len(entries),
        "sources": len(targets),
        "healthy_channels": len(entries) - len(dead_channels),
        "dead_channels": sorted(dead_channels),
        "dead_streams": dead_streams,
        "language_mismatches": mismatches,
        "untagged_audio": untagged,
        "duplicates": duplicates(entries),
    }


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--country",
                        help="comma-separated country codes; default every code")
    parser.add_argument("--referer-map")
    parser.add_argument("--timeout", type=float, default=audit.DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--workers", type=int, default=audit.DEFAULT_WORKERS)
    parser.add_argument("--max-seconds", type=float,
                        default=audit.DEFAULT_MAX_SECONDS,
                        help="per-country deadline")
    parser.add_argument("--max-bytes", type=int, default=audit.DEFAULT_MAX_BYTES)
    parser.add_argument("--insecure", action="store_true")
    args = parser.parse_args(argv)

    metadata = yaml.safe_load(open(args.metadata, encoding="utf-8")) or []
    wanted = ({code.strip().upper() for code in args.country.split(",") if code.strip()}
              if args.country else None)
    groups = collections.defaultdict(list)
    for entry in metadata:
        code = str(entry.get("country_code") or "").strip().upper()
        if code and (wanted is None or code in wanted):
            groups[code].append(entry)
    referer_map = playlists.load_referer_map(args.referer_map)
    os.makedirs(args.out_dir, exist_ok=True)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    index = {}
    for code in sorted(groups):
        print(f"country audit: {code} ({len(groups[code])} channels)",
              file=sys.stderr, flush=True)
        report = audit_country(code, groups[code], referer_map, args, now)
        with open(os.path.join(args.out_dir, f"{code}.yml"), "w",
                  encoding="utf-8") as handle:
            yaml.safe_dump(report, handle, allow_unicode=True, sort_keys=False)
        index[code] = {"channels": report["channels"],
                       "dead_channels": len(report["dead_channels"]),
                       "dead_streams": len(report["dead_streams"]),
                       "language_mismatches": len(report["language_mismatches"]),
                       "untagged_audio": len(report["untagged_audio"]),
                       "duplicates": len(report["duplicates"])}
    with open(os.path.join(args.out_dir, "index.yml"), "w", encoding="utf-8") as handle:
        yaml.safe_dump({"generated_at": now, "countries": index}, handle,
                       allow_unicode=True, sort_keys=True)
    print(json.dumps({"countries": len(index), "index": os.path.join(
        args.out_dir, "index.yml")}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
