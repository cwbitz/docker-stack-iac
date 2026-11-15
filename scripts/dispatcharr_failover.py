#!/usr/bin/env python3
"""Attach the declared fallback streams to their Dispatcharr channels.

Usage: dispatcharr_failover.py --playlist <file> [--playlist <file> ...]
                               --api-url <url> --api-key-file <file> [--check]

The generated playlists carry `alt_urls` next to a channel's primary `url`.
Dispatcharr keys a stream by its URL, so the alternates cannot ride in the M3U
import without creating duplicate channels; they are created (or reused) as
streams and attached to the existing channel, which then fails over to them.

Prints a JSON summary on stdout and exits 1 on the first API error.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

import yaml

BACKUP_SUFFIX = " (backup)"
# The slate stream of the could_not_dispatch plugin must stay last in the list.
SLATE_NAME = "Could Not Dispatch"
TIMEOUT = 60
# Dispatcharr rejects a stream URL over Django's 2048-character limit or with
# whitespace, and the panel is the one that decides: skip, do not abort.
MAX_URL_LENGTH = 2048
SKIPPED_URL_SAMPLES = 10


class ApiError(RuntimeError):
    """A Dispatcharr API call returned a non-success response."""


class Api:
    def __init__(self, base_url, api_key, opener=None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.opener = opener or urllib.request.build_opener()

    def _request(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        url = path if str(path).startswith("http") else f"{self.base_url}{path}"
        request = urllib.request.Request(
            url,
            data=data,
            method=method,
            headers={
                "X-API-Key": self.api_key,
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        try:
            with self.opener.open(request, timeout=TIMEOUT) as response:
                payload = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise ApiError(f"{method} {path}: HTTP {error.code} {detail}") from error
        except urllib.error.URLError as error:
            raise ApiError(f"{method} {path}: {error.reason}") from error
        return json.loads(payload) if payload else None

    def list_channels(self):
        """Every channel, walking the paginated list (the API caps a page)."""
        rows = []
        path = "/api/channels/channels/?page_size=10000&visibility_filter=all"
        while path:
            payload = self._request("GET", path)
            rows.extend(_rows(payload))
            path = (payload or {}).get("next") if isinstance(payload, dict) else None
        return rows

    def list_streams(self, tvg_id):
        query = urllib.parse.urlencode({"tvg_id": tvg_id, "page_size": 200})
        return _rows(self._request("GET", f"/api/channels/streams/?{query}"))

    def channel_streams(self, channel_id):
        return _rows(
            self._request("GET", f"/api/channels/channels/{channel_id}/streams/")
        )

    def create_stream(self, name, url, tvg_id, logo_url):
        body = {"name": name, "url": url}
        if tvg_id:
            body["tvg_id"] = tvg_id
        if logo_url:
            body["logo_url"] = logo_url
        return self._request("POST", "/api/channels/streams/", body)

    def set_channel_streams(self, channel_id, stream_ids):
        return self._request(
            "PATCH",
            f"/api/channels/channels/{channel_id}/",
            {"streams": stream_ids},
        )


def _rows(payload):
    if isinstance(payload, dict):
        return payload.get("results") or []
    return payload or []


def load_channels(paths):
    """Channels that declare fallback streams, keyed by guide id."""
    channels = {}
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            playlist = yaml.safe_load(handle) or {}
        for channel in playlist.get("channels") or []:
            urls = channel.get("alt_urls") or []
            tvg_id = (channel.get("tvg_id") or "").strip()
            if not urls or not tvg_id:
                continue
            channels.setdefault(
                tvg_id,
                {
                    "name": channel.get("name") or tvg_id,
                    "url": channel.get("url") or "",
                    "logo": channel.get("logo") or "",
                    "alt_urls": [],
                },
            )
            known = channels[tvg_id]["alt_urls"]
            for url in urls:
                if url and url != channels[tvg_id]["url"] and url not in known:
                    known.append(url)
    return channels


def reconcile(api, channels, dry_run=False, max_streams=0):
    """Converge each channel's attached streams; return a summary mapping."""
    by_tvg = {}
    for row in api.list_channels():
        by_tvg.setdefault(row.get("tvg_id") or "", row)

    summary = {
        "channels": 0,
        "changed_channels": 0,
        "created_streams": 0,
        "attached_streams": 0,
        "missing_channels": [],
        "skipped_urls": [],
        "skipped_count": 0,
        "planned": [],
    }
    for tvg_id, entry in sorted(channels.items()):
        channel = by_tvg.get(tvg_id)
        if channel is None:
            summary["missing_channels"].append(tvg_id)
            continue
        summary["channels"] += 1
        channel_id = channel["id"]
        current = api.channel_streams(channel_id)
        kept = [row for row in current if not _is_backup(row)]
        slates = [row for row in kept if (row.get("name") or "").strip() == SLATE_NAME]
        desired = [row["id"] for row in kept if row not in slates]
        known_urls = {row.get("url"): row["id"] for row in current}
        known_urls.update(
            {row.get("url"): row["id"] for row in api.list_streams(tvg_id)}
        )

        allowed = max(0, max_streams - 1) if max_streams > 0 else None
        created_any = False
        for url in (entry["alt_urls"][:allowed] if allowed is not None else entry["alt_urls"]):
            if not creatable_url(url):
                _skip_url(summary, url)
                continue
            stream_id = known_urls.get(url)
            if stream_id is None:
                if dry_run:
                    summary["created_streams"] += 1
                    created_any = True
                    continue
                try:
                    created = api.create_stream(
                        f"{entry['name']}{BACKUP_SUFFIX}", url, tvg_id, entry["logo"]
                    )
                except ApiError as error:
                    if "HTTP 400" not in str(error):
                        raise
                    _skip_url(summary, url)
                    continue
                summary["created_streams"] += 1
                created_any = True
                stream_id = created["id"]
                known_urls[url] = stream_id
            if stream_id not in desired:
                desired.append(stream_id)
                if stream_id not in {row["id"] for row in current}:
                    summary["attached_streams"] += 1

        desired += [row["id"] for row in slates]
        if not created_any and desired == [row["id"] for row in current]:
            continue
        summary["changed_channels"] += 1
        summary["planned"].append(
            {"channel": entry["name"], "tvg_id": tvg_id, "streams": len(desired)}
        )
        if not dry_run and desired != [row["id"] for row in current]:
            api.set_channel_streams(channel_id, desired)
    return summary


def _is_backup(row):
    return str(row.get("name") or "").endswith(BACKUP_SUFFIX)


def creatable_url(url):
    """Whether Dispatcharr's stream serializer will accept this URL."""
    if not isinstance(url, str) or not url or len(url) > MAX_URL_LENGTH:
        return False
    if any(char.isspace() for char in url):
        return False
    return url.lower().startswith(("http://", "https://"))


def _skip_url(summary, url):
    summary["skipped_count"] += 1
    if len(summary["skipped_urls"]) < SKIPPED_URL_SAMPLES:
        summary["skipped_urls"].append(url)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--playlist", action="append", required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--max-streams", type=int, default=0)
    args = parser.parse_args(argv)

    with open(args.api_key_file, encoding="utf-8") as handle:
        api_key = handle.read().strip()
    if not api_key:
        print("empty API key file", file=sys.stderr)
        return 1

    channels = load_channels(args.playlist)
    if not channels:
        print(json.dumps({"channels": 0, "changed_channels": 0}))
        return 0
    try:
        summary = reconcile(Api(args.api_url, api_key), channels, args.check, args.max_streams)
    except ApiError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
