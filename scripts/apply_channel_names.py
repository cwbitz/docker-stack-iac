#!/usr/bin/env python3
"""Apply a channel-name policy to Dispatcharr.

The default policy is ``[CC] <name>``: CC comes from the channel title and the
tvg-id feed (``AXNBlack.us@CzechRepublic`` -> CZ), and the base name drops an
existing prefix plus quality/geo suffixes. A per-tvg_id override wins verbatim.

The name is recomputed from the row's freshly synced ``name`` on every run, so
an upstream rename or feed change reaches the panel on the next M3U sync. The
write lands in ``ChannelOverride`` for auto-created channels, which keeps the
name stable until then.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from iptv_names import display_name


def target_name(channel: dict, overrides: dict, template: str) -> str:
    """The policy name for a channel, from its freshly synced row."""
    tvg_id = str(channel.get("tvg_id") or "").strip()
    source = str(channel.get("name") or channel.get("effective_name") or "")
    target = overrides.get(tvg_id)
    if target is None:
        target = display_name(tvg_id, source, template)
    return str(target).strip()


def main(argv=None):
    import yaml

    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    payload = yaml.safe_load(open(args.config, encoding="utf-8")) or {}
    config = payload.get("channel_names") if isinstance(payload.get("channel_names"), dict) else payload
    template = str(config.get("format") or "[{cc}] {name}")
    overrides = config.get("overrides") or {}
    base = args.api_url.rstrip("/")
    key = open(args.api_key_file, encoding="utf-8").read().strip()

    def call(method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"X-API-Key": key, "Accept": "application/json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read() or b"{}")

    def rows(path):
        out = []
        while path:
            payload = call("GET", path)
            out.extend(payload.get("results", []) if isinstance(payload, dict) else payload)
            nxt = payload.get("next") if isinstance(payload, dict) else None
            path = nxt[len(base):] if nxt and nxt.startswith(base) else None
        return out

    channels = rows("/api/channels/channels/?page_size=10000&visibility_filter=all")

    def apply(channel):
        current = str(channel.get("effective_name") or channel.get("name") or "")
        target = target_name(channel, overrides, template)
        if not target or target == current:
            return None
        if not args.dry_run:
            body = ({"override": {"name": target}}
                    if channel.get("auto_created") else {"name": target})
            try:
                call("PATCH", f"/api/channels/channels/{channel['id']}/", body)
            except urllib.error.HTTPError as error:
                print(f"{current!r}: HTTP {error.code} {error.read(160)!r}",
                      file=sys.stderr)
                return None
        return current, target

    changed = 0
    samples = []
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(apply, channel) for channel in channels]
        for future in as_completed(futures):
            outcome = future.result()
            if not outcome:
                continue
            changed += 1
            if len(samples) < 10:
                samples.append(outcome)
    print(json.dumps({"channels": len(channels), "changed": changed,
                      "samples": samples}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
