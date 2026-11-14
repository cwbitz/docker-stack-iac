#!/usr/bin/env python3
"""Turn the latest iptv_checker results into the playlist denylist.

A channel is dead only when every stream the checker probed for it is Dead;
Skipped, Cancelled and missing rows keep it. The metadata stays complete so a
channel that recovers on a later run leaves the denylist and returns to every
generated lineup.
"""
import argparse
import json
import os
from collections import defaultdict

GENERATED_MARKER = "# Generated from iptv_checker_results.json - do not edit by hand."


def unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def load_results(path):
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict):
        payload = payload.get("results") or []
    return [row for row in payload if isinstance(row, dict)]


def load_metadata(path):
    """Read the tvg_id/url pairs without a YAML dependency."""
    rows = []
    current = None
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("- "):
                if current:
                    rows.append(current)
                current = {"tvg_id": None, "url": None}
                line = line[2:]
            if current is None:
                continue
            key, separator, value = line.strip().partition(": ")
            if not separator:
                continue
            key = key.strip()
            if key in ("tvg_id", "url"):
                current[key] = unquote(value)
    if current:
        rows.append(current)
    return [row for row in rows if row["tvg_id"] and row["url"]]


def load_referer_map(path):
    """The generated proxy map; a missing file leaves the URLs untouched."""
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle)
    if not isinstance(payload, dict) or not payload.get("proxy_base"):
        return None
    return payload


def normalize_url(url, referer_map):
    """Map a proxied stream URL back to the upstream URL in the metadata."""
    if not referer_map or not url:
        return url
    prefix = str(referer_map["proxy_base"]).rstrip("/") + "/"
    if not url.startswith(prefix):
        return url
    identifier, _, tail = url[len(prefix):].partition("/")
    for entry in referer_map.get("mappings") or []:
        if str(entry.get("id")) == identifier:
            return f"{entry.get('prefix') or ''}{tail}"
    return url


def dead_channel_ids(rows, metadata, referer_map=None):
    by_url = defaultdict(set)
    for row in metadata:
        url = (row.get("url") or "").strip()
        if url:
            by_url[url].add(row.get("tvg_id"))

    groups = defaultdict(list)
    for row in rows:
        normalized = normalize_url((row.get("stream_url") or "").strip(), referer_map)
        key = row.get("channel_id") or normalized
        groups[key].append((row, normalized))

    dead_urls = set()
    dead_channels = 0
    for group in groups.values():
        statuses = [str(row.get("status") or "").strip().lower() for row, _ in group]
        if statuses and all(status == "dead" for status in statuses):
            dead_channels += 1
            for _, url in group:
                if url:
                    dead_urls.add(url)

    dead_ids = set()
    for url in dead_urls:
        dead_ids.update(by_url.get(url, set()))
    dead_ids.discard(None)
    return dead_ids, dead_urls, dead_channels


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", required=True)
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--referer-map", help="generated referer-proxy.json; normalizes proxied URLs")
    args = parser.parse_args()

    rows = load_results(args.results)
    metadata = load_metadata(args.metadata)
    referer_map = load_referer_map(args.referer_map)
    dead_ids, dead_urls, dead_channels = dead_channel_ids(rows, metadata, referer_map)

    lines = [GENERATED_MARKER, "channels:"]
    lines.extend(f"  - {tvg_id}" for tvg_id in sorted(dead_ids))
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")

    print(json.dumps({
        "results": len(rows),
        "dead_channels": dead_channels,
        "dead_urls": len(dead_urls),
        "metadata_rows_marked": len(dead_ids),
        "metadata_rows": len(metadata),
    }, indent=1))
    if dead_urls and not dead_ids:
        print("warning: no dead stream URL matched a metadata row; "
              "the results may come from a different playlist refresh")


if __name__ == "__main__":
    main()
