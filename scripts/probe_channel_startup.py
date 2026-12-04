#!/usr/bin/env python3
"""Probe every channel's primary stream for a 15 second start.

Runs inside the Dispatcharr container (it resolves ``nginx-iptv`` and uses the
same egress as playback). For each channel it takes the first stream that is not
the could_not_dispatch slate, fetches up to 64 KiB and records whether bytes
arrived within the timeout. The JSON report includes the channel's stream
profile, group and host so the failures can be grouped by profile and routing.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

DEFAULT_API = "http://127.0.0.1:9191"
DEFAULT_KEY = "/data/import/api.key"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
SLATE = "could-not-dispatch"


def api(base: str, key: str, path: str):
    request = urllib.request.Request(
        base + path, headers={"X-API-Key": key, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read() or b"{}")


def rows(base: str, key: str, path: str):
    out = []
    while path:
        page = api(base, key, path)
        out.extend(page.get("results", []) if isinstance(page, dict) else page)
        nxt = page.get("next") if isinstance(page, dict) else None
        path = nxt[len(base):] if nxt and nxt.startswith(base) else None
    return out


def probe(url: str, timeout: float) -> tuple[bool, int, float, str]:
    started = time.monotonic()
    try:
        request = urllib.request.Request(
            url, headers={"User-Agent": UA, "Range": "bytes=0-65535",
                          "Accept": "*/*"})
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = response.read(65536)
            elapsed = time.monotonic() - started
            ok = response.status < 400 and len(data) > 0
            return ok, len(data), elapsed, "" if ok else f"HTTP {response.status}"
    except urllib.error.HTTPError as error:
        return False, 0, time.monotonic() - started, f"HTTP {error.code}"
    except Exception as error:  # noqa: BLE001 - report the reason verbatim
        return False, 0, time.monotonic() - started, str(error)[:200]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", default=DEFAULT_API)
    parser.add_argument("--api-key-file", default=DEFAULT_KEY)
    parser.add_argument("--timeout", type=float, default=15.0)
    parser.add_argument("--workers", type=int, default=48)
    parser.add_argument("--out", default="/data/import/reports/startup.json")
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args(argv)

    key = open(args.api_key_file, encoding="utf-8").read().strip()
    profiles = {p["id"]: p.get("name") for p in
                rows(args.api_url, key, "/api/core/streamprofiles/")}
    streams = {s["id"]: s for s in
               rows(args.api_url, key, "/api/channels/streams/?page_size=10000")}
    channels = rows(args.api_url, key,
                    "/api/channels/channels/?page_size=10000&visibility_filter=all")
    if args.limit:
        channels = channels[:args.limit]

    jobs = []
    for channel in channels:
        pairs = [(streams[sid].get("name") or "", streams[sid].get("url") or "")
                 for sid in channel.get("streams") or [] if sid in streams]
        primary = next((url for name, url in pairs
                        if url and name != "Could Not Dispatch" and "/slate.ts" not in url), "")
        jobs.append((channel, primary))

    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(probe, url, args.timeout): (channel, url)
                   for channel, url in jobs if url}
        for done, future in enumerate(as_completed(futures), 1):
            channel, url = futures[future]
            ok, size, elapsed, error = future.result()
            host = url.split("/")[2] if "//" in url else ""
            results.append({
                "id": channel.get("id"),
                "name": channel.get("effective_name"),
                "tvg_id": channel.get("tvg_id"),
                "group": channel.get("effective_channel_group") or channel.get("channel_group_id"),
                "profile": profiles.get(channel.get("stream_profile_id")),
                "host": host,
                "url": url,
                "ok": ok,
                "size": size,
                "seconds": round(elapsed, 2),
                "error": error,
            })
            if done % 500 == 0:
                print(f"{done}/{len(futures)}", file=sys.stderr, flush=True)

    failures = [r for r in results if not r["ok"]]
    summary = {
        "probed": len(results),
        "ok": len(results) - len(failures),
        "failed": len(failures),
        "by_profile": dict(Counter(r["profile"] for r in failures).most_common()),
        "top_hosts": dict(Counter(r["host"] for r in failures).most_common(25)),
        "slowest": sorted(results, key=lambda r: -r["seconds"])[:20],
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump({"summary": summary, "results": results}, handle,
                  ensure_ascii=False, indent=1)
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
