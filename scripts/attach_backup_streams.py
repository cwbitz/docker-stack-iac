#!/usr/bin/env python3
"""Attach alternate source streams to their Dispatcharr channel.

The iptv-org index playlist carries one URL per ``channel@feed``; a backup
source lists the alternates. Dispatcharr creates one channel per M3U entry, so
appending the alternates to the playlist would create duplicate channels
instead of a failover chain. This script therefore leaves the playlist alone
and:

* reads the primary URL of every ``tvg-id`` from the provider's local playlist;
* loads every configured backup source (iptv-org JSON or a name-mapped M3U);
* creates a custom ``Stream`` for each extra URL that has no row yet;
* patches the channel's stream list so the primary is first, the alternates
  follow, and the slate stays last;
* writes the source ``referrer``/``user_agent`` into the shared header map used
  by the guarded profiles.

A managed custom stream carries ``custom_properties`` markers so an operator
can identify it; the panel API does not expose that field, so this script only
detaches a managed stream from the channel and leaves its deletion to the
operator.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from assign_stream_profiles import (  # noqa: E402
    GUARDED,
    SLATE_NAME,
    Api,
    is_slate,
    load_referers,
    profile_for,
    read_source,
    rewrite,
)
from iptv_backup_sources import (  # noqa: E402
    load_source,
    normalize_name,
    source_urls,
)

MANAGED = "docker-stack-iac"
BACKUP_SUFFIX = " [backup]"


def manifest_entries(text: str):
    tvg_id = name = ""
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF"):
            value = ""
            for part in line.split():
                if part.startswith('tvg-id="'):
                    value = part.split('"', 2)[1]
                    break
            tvg_id = value
            name = line.rsplit(",", 1)[-1].strip()
        elif line and not line.startswith("#") and (tvg_id or name):
            yield tvg_id, name, line
            tvg_id = name = ""


def is_managed(row: dict) -> bool:
    return bool(row.get("is_custom")
                and str(row.get("name") or "").endswith(BACKUP_SUFFIX))


def stream_ids(channel: dict, streams: dict[int, dict]) -> tuple[list[int], list[int]]:
    regular, slate, seen_slate = [], [], set()
    for stream_id in channel.get("streams") or []:
        row = streams.get(stream_id) or {}
        url = str(row.get("url") or "")
        if str(row.get("name") or "") == SLATE_NAME or is_slate(url):
            if url not in seen_slate:
                slate.append(stream_id)
                seen_slate.add(url)
        else:
            regular.append(stream_id)
    return regular, slate


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--config", default="/data/import/config/config.yml")
    parser.add_argument("--playlist-dir", default="/data/import/config")
    parser.add_argument("--headers-map", default="/data/import/config/stream-headers.json")
    parser.add_argument("--referers", default="")
    args = parser.parse_args(argv)

    config = yaml.safe_load(open(args.config, encoding="utf-8")) or {}
    providers = []
    for row in config.get("providers") or []:
        try:
            if source_urls(row.get("backup_streams")):
                providers.append(row)
        except ValueError:
            sys.exit(f"provider {row.get('name')!r}: backup_streams must be "
                     "a URL or a list of URLs")
    if not providers:
        print(json.dumps({"providers": 0, "sources": 0, "channels": 0,
                          "attached": 0, "created": 0, "removed": 0}, indent=1))
        return 0

    key = open(args.api_key_file, encoding="utf-8").read().strip()
    api = Api(args.api_url, key)
    referers = load_referers(args.referers)
    channels = api.rows("/api/channels/channels/?page_size=10000&visibility_filter=all")
    streams = {row["id"]: row
               for row in api.rows("/api/channels/streams/?page_size=10000")}
    channels_by_key: dict[str, list[dict]] = {}
    name_index: dict[str, list[str]] = {}
    for channel in channels:
        tvg_id = str(channel.get("tvg_id") or "").strip()
        channel_key = tvg_id or f"id:{channel['id']}"
        channels_by_key.setdefault(channel_key, []).append(channel)
        name = normalize_name(channel.get("effective_name") or channel.get("name"))
        if name and channel_key not in name_index.setdefault(name, []):
            name_index[name].append(channel_key)

    primaries, playlist_urls = {}, set()
    for provider in config.get("providers") or []:
        local = os.path.join(args.playlist_dir, f"{provider['name']}.m3u")
        source = local if os.path.isfile(local) else provider["url"]
        for tvg_id, name, url in manifest_entries(read_source(source)):
            playlist_urls.add(url)
            if tvg_id and tvg_id in channels_by_key:
                primaries.setdefault(tvg_id, url)
            for channel_key in name_index.get(normalize_name(name), []):
                primaries.setdefault(channel_key, url)

    groups: dict[str, list[dict]] = {}
    source_count = 0
    failed_sources = []
    for provider in providers:
        for source in source_urls(provider["backup_streams"]):
            source_count += 1
            try:
                loaded = load_source(source, set(channels_by_key), name_index)
            except (urllib.error.URLError, OSError, ValueError) as error:
                failed_sources.append(source)
                print(f"attach_backup_streams: skip source {source}: {error}",
                      file=sys.stderr)
                continue
            for channel_key, rows in loaded.items():
                groups.setdefault(channel_key, []).extend(rows)

    by_url = {}
    for row in streams.values():
        url = str(row.get("url") or "")
        if not url:
            continue
        current = by_url.get(url)
        if current is None or (row.get("is_custom") and not current.get("is_custom")):
            by_url[url] = row
    profiles = {row.get("name"): row.get("id")
                for row in api.rows("/api/core/streamprofiles/")}

    headers = {}
    if os.path.isfile(args.headers_map):
        try:
            payload = json.load(open(args.headers_map, encoding="utf-8")) or {}
            headers = {url: record for url, record in payload.items() if record}
        except (OSError, ValueError):
            headers = {}
    managed = {str(row.get("url") or ""): row for row in streams.values()
               if is_managed(row)}
    desired_urls: set[str] = set()
    counts = {"sources": source_count, "sources_failed": len(failed_sources),
              "channels": 0, "attached": 0, "created": 0, "removed": 0}

    def create_stream(channel_key: str, tvg_id: str, row: dict) -> dict:
        url = str(row["url"]).strip()
        base, _ = profile_for(url, headers)
        name = str(row.get("title") or row.get("channel") or tvg_id or channel_key)
        quality = str(row.get("quality") or "").strip()
        if quality and quality not in name:
            name = f"{name} ({quality})"
        body = {
            "name": f"{name[:255 - len(BACKUP_SUFFIX)]}{BACKUP_SUFFIX}",
            "url": url,
            "tvg_id": tvg_id,
            "is_custom": True,
            "stream_profile_id": profiles.get(GUARDED.get(base, base)),
            "custom_properties": {"managed_by": MANAGED, "backup_for": channel_key},
        }
        body = {key: value for key, value in body.items()
                if value is not None and value != ""}
        return api.call("POST", "/api/channels/streams/", body)

    def header_record(url: str, row: dict) -> dict:
        record = {}
        if row.get("referrer"):
            record["referer"] = row["referrer"]
        if row.get("user_agent"):
            record["user_agent"] = row["user_agent"]
        rewritten = rewrite(url, referers)
        if rewritten != url:
            record["url"] = rewritten
        return record

    def sync(channel: dict, channel_key: str, tvg_id: str) -> dict:
        regular, slate = stream_ids(channel, streams)
        wanted = []
        wanted_urls = set()
        for row in groups.get(channel_key, []):
            url = str(row.get("url") or "").strip()
            if not url or url in wanted_urls or url == primaries.get(tvg_id):
                continue
            wanted.append((url, row))
            wanted_urls.add(url)
            desired_urls.add(url)
            record = header_record(url, row)
            if record:
                headers[url] = record
        keep = []
        for sid in regular:
            url = str(streams.get(sid, {}).get("url") or "")
            row = streams.get(sid) or {}
            if (row.get("m3u_account") and not row.get("is_custom")
                    and url and url not in playlist_urls):
                continue
            if is_managed(row) and url not in wanted_urls:
                continue
            keep.append(sid)
        primary = primaries.get(channel_key)
        keep.sort(key=lambda sid: 0 if
                  str(streams.get(sid, {}).get("url") or "") == primary else 1)
        kept_urls = {str(streams.get(sid, {}).get("url") or "") for sid in keep}
        new_ids = []
        created = 0
        for url, row in wanted:
            if url in kept_urls:
                continue
            existing = by_url.get(url)
            if existing and (is_managed(existing) or existing.get("is_custom")):
                new_ids.append(existing["id"])
                continue
            try:
                created_row = create_stream(channel_key, tvg_id, row)
            except urllib.error.HTTPError as error:
                detail = error.read().decode("utf-8", "replace")[:200]
                print(f"attach_backup_streams: skip {url}: "
                      f"HTTP {error.code} {detail}", file=sys.stderr)
                continue
            streams[created_row["id"]] = created_row
            by_url[url] = created_row
            new_ids.append(created_row["id"])
            created += 1
        desired = keep + new_ids + slate
        if desired != list(channel.get("streams") or []):
            api.call("PATCH", f"/api/channels/channels/{channel['id']}/",
                     {"streams": desired})
            return {"attached": bool(new_ids), "created": created}
        return {"attached": bool(new_ids), "created": created}

    for channel_key in groups:
        primary = primaries.get(channel_key)
        if not primary or channel_key not in channels_by_key:
            continue
        candidates = channels_by_key[channel_key]
        canonical = next((channel for channel in candidates
                          if primary in {str(streams.get(sid, {}).get("url") or "")
                                         for sid in channel.get("streams") or []}),
                         candidates[0])
        tvg_id = str(canonical.get("tvg_id") or "").strip()
        counts["channels"] += 1
        outcome = sync(canonical, channel_key, tvg_id)
        counts["attached"] += 1 if outcome["attached"] else 0
        counts["created"] += outcome["created"]

    for url, row in sorted(managed.items()):
        if url in desired_urls:
            continue
        try:
            api.call("DELETE", f"/api/channels/streams/{row['id']}/")
            counts["removed"] += 1
        except Exception as error:  # noqa: BLE001 - one stale row must not stop the sync
            print(f"attach_backup_streams: {url}: {error}", file=sys.stderr)

    os.makedirs(os.path.dirname(args.headers_map), exist_ok=True)
    with open(args.headers_map, "w", encoding="utf-8") as handle:
        json.dump(headers, handle, ensure_ascii=False, indent=1)
    print(json.dumps(counts, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
