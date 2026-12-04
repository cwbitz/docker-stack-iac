#!/usr/bin/env python3
"""Regenerate the iptv-org/epg channel list from the running Dispatcharr panel.

Runs on the managed host (systemd timer) after the M3U refresh:

1. read the Dispatcharr channels' effective tvg-ids;
2. map each id to the first iptv-org guide entry whose site the epg image ships;
3. write the epg stack's ``channels.xml`` when it changed; the epg container's
   daily grab (10:00) picks it up. ``--restart`` forces an immediate grab.

Stdlib only; the API key is read from the Dispatcharr volume.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.request
from xml.sax.saxutils import escape, quoteattr

DEFAULT_GUIDES = "https://iptv-org.github.io/api/guides.json"
PAGE = "/api/channels/channels/?page_size=10000&visibility_filter=all"


def run(argv: list[str], check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(argv, check=check, capture_output=True, text=True)


def api_key() -> str:
    return run(["docker", "exec", "dispatcharr", "cat", "/data/import/api.key"]).stdout.strip()


def channels(base: str, key: str) -> dict[str, str]:
    out: dict[str, str] = {}
    path = PAGE
    while path:
        request = urllib.request.Request(
            base.rstrip("/") + path,
            headers={"X-API-Key": key, "Accept": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            payload = json.loads(response.read() or b"{}")
        for row in payload.get("results", []) if isinstance(payload, dict) else payload:
            tvg = str(row.get("effective_tvg_id") or row.get("tvg_id") or "").strip()
            if tvg:
                out[tvg] = str(row.get("effective_name") or row.get("name") or tvg)
        nxt = payload.get("next") if isinstance(payload, dict) else None
        path = nxt[len(base):] if nxt and nxt.startswith(base) else None
    return out


def supported_sites(container: str) -> set[str]:
    result = run(["docker", "exec", container, "sh", "-c", "ls /epg/sites"])
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def guide_map(guides_url: str) -> dict[str, dict]:
    request = urllib.request.Request(guides_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=300) as response:
        guides = json.loads(response.read())
    first: dict[str, dict] = {}
    for entry in guides:
        channel = entry.get("channel")
        if not channel:
            continue
        feed = entry.get("feed")
        key = f"{channel}@{feed}" if feed else channel
        if key not in first:
            first[key] = entry
    return first


def render(tvg_ids: dict[str, str], guides: dict[str, dict], sites: set[str]) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<channels>"]
    matched = 0
    for tvg in sorted(tvg_ids):
        entry = guides.get(tvg)
        if not entry or entry.get("site") not in sites:
            continue
        matched += 1
        site = entry["site"]
        site_id = entry.get("site_id") or ""
        lang = entry.get("lang") or "en"
        lines.append(
            f"  <channel site={quoteattr(site)} site_id={quoteattr(site_id)} "
            f"lang={quoteattr(lang)} xmltv_id={quoteattr(tvg)}>"
            f"{escape(tvg_ids[tvg])}</channel>")
    lines.append("</channels>")
    print(f"channels={len(tvg_ids)} matched={matched} sites={len(sites)}")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--channels-xml", required=True)
    parser.add_argument("--guides-url", default=DEFAULT_GUIDES)
    parser.add_argument("--epg-container", default="epg")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--restart", action="store_true",
                        help="restart the epg container instead of waiting for its daily grab")
    args = parser.parse_args(argv)

    tvg_ids = channels(args.api_url, api_key())
    sites = supported_sites(args.epg_container)
    payload = render(tvg_ids, guide_map(args.guides_url), sites)

    target = args.channels_xml
    directory = os.path.dirname(target) or "."
    if not args.dry_run:
        os.makedirs(directory, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=directory,
                                     prefix=".channels.", suffix=".tmp",
                                     delete=False) as handle:
        handle.write(payload)
        temp = handle.name
    try:
        if os.path.isfile(target):
            with open(target, encoding="utf-8") as current:
                if current.read() == payload:
                    print(f"{target} unchanged")
                    return 0
        if args.dry_run:
            print(f"would write {target}")
            return 0
        os.replace(temp, target)
        print(f"wrote {target}")
        if args.restart:
            run(["docker", "restart", args.epg_container])
            print(f"restarted {args.epg_container}")
        return 0
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


if __name__ == "__main__":
    sys.exit(main())
