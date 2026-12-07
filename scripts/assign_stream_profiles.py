#!/usr/bin/env python3
"""Assign Dispatcharr stream profiles and radio flags from the imported M3U.

Runs inside the Dispatcharr container after an M3U sync. It reads the source
M3U for the per-channel ``#EXTVLCOPT`` Referer/User-Agent, writes the header
map consumed by ``streamlink_headers.py``, ensures the ``Streamlink (headers)``
and ``yt-dlp`` profiles, and assigns one profile per channel:

- YouTube hosts -> yt-dlp
- a channel with Referer/User-Agent -> Streamlink (headers)
- HLS/DASH -> Streamlink
- every other URL -> FFmpeg
- ``radio="true"``/``radio`` in the name -> set the channel's ``is_radio`` flag

The referer map is optional. With it, URLs covered by a ``proxy: true`` or
``sni: false`` mapping are rewritten to the nginx-iptv edge, which owns the
SNI-off and certificate rules the panel cannot express.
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
from concurrent.futures import ThreadPoolExecutor, as_completed

import yaml

HEADERS_PROFILE = "Streamlink (headers)"
FFMPEG_HEADERS_PROFILE = "FFmpeg (headers)"
YTDLP_PROFILE = "yt-dlp"
SLATE_NAME = "Could Not Dispatch"
YTDLP_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
GUARDED = {
    "Streamlink": "Streamlink (guarded)",
    "FFmpeg": "FFmpeg (guarded)",
    "Streamlink (headers)": "Streamlink (headers, guarded)",
    "FFmpeg (headers)": "FFmpeg (headers, guarded)",
    "FFmpeg (loop)": "FFmpeg (loop, guarded)",
    "Streamlink (insecure)": "Streamlink (insecure, guarded)",
    "Streamlink (headers, insecure)": "Streamlink (headers, insecure, guarded)",
    "yt-dlp": "yt-dlp (guarded)",
}
ATTR = re.compile(r'([A-Za-z0-9_-]+)=("[^"]*"|[^,\s]*)')


def attrs(line: str) -> dict[str, str]:
    return {key.lower(): value.strip('"') for key, value in ATTR.findall(line)}


def manifest_entries(text: str):
    """Yield (tvg_id, name, url, headers, is_radio) for every M3U entry."""
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF"):
            if current and current.get("url"):
                yield current
            parsed = attrs(line)
            current = {
                "tvg_id": parsed.get("tvg-id", ""),
                "name": line.rsplit(",", 1)[-1].strip(),
                "url": "",
                "headers": {},
                "is_radio": str(parsed.get("radio", "")).lower() in ("1", "true")
                           or parsed.get("stream_type", "").lower() == "radio_streams",
            }
            for key, target in (("http-referrer", "referer"),
                                ("http-user-agent", "user_agent")):
                if parsed.get(key):
                    current["headers"][target] = parsed[key]
        elif line.startswith("#EXTVLCOPT") and current is not None:
            option = line.split(":", 1)[1] if ":" in line else ""
            for key, target in (("http-referrer=", "referer"),
                                ("http-user-agent=", "user_agent")):
                if option.startswith(key):
                    current["headers"][target] = option[len(key):].strip()
        elif line and not line.startswith("#") and current is not None and not current["url"]:
            current["url"] = line
    if current and current.get("url"):
        yield current


def load_referers(path: str) -> dict:
    if not path or not os.path.isfile(path):
        return {}
    payload = yaml.safe_load(open(path, encoding="utf-8")) or {}
    mappings = {}
    for row in payload.get("mappings") or []:
        if row.get("id") and row.get("host"):
            row = dict(row)
            row.setdefault("prefix",
                           f"{row.get('scheme') or 'https'}://{row['host']}"
                           f"{row.get('path') or '/'}")
            mappings[row["id"]] = row
    proxy = {mid for mid, row in mappings.items()
             if row.get("proxy") or row.get("sni") is False}
    for row in mappings.values():
        targets = {redirect.get("to") for redirect in row.get("redirects") or []
                   if redirect.get("to")}
        if targets & proxy:
            proxy.add(row.get("id"))
    base = str(payload.get("proxy_base") or "http://nginx-iptv").rstrip("/")
    return {"base": base, "mappings": [row for row in mappings.values()
                                       if row.get("id") in proxy]}


def rewrite(url: str, referers: dict) -> str:
    for row in referers.get("mappings") or []:
        prefix = str(row.get("prefix") or "")
        if prefix and url.startswith(prefix):
            rest = url[len(prefix):].lstrip("/")
            return f"{referers['base']}/{row['id']}/{rest}"
    return url


class Api:
    def __init__(self, base: str, key: str):
        self.base = base.rstrip("/")
        self.key = key

    def call(self, method: str, path: str, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            self.base + path, data=data, method=method,
            headers={"X-API-Key": self.key, "Accept": "application/json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read() or b"{}")

    def rows(self, path: str):
        out = []
        while path:
            payload = self.call("GET", path)
            out.extend(payload.get("results", []) if isinstance(payload, dict) else payload)
            nxt = payload.get("next") if isinstance(payload, dict) else None
            path = nxt[len(self.base):] if nxt and nxt.startswith(self.base) else None
        return out


def ensure_profile(api: Api, name: str, command: str, parameters: str) -> int:
    rows = api.rows("/api/core/streamprofiles/")
    row = next((item for item in rows if item.get("name") == name), None)
    body = {"name": name, "command": command, "parameters": parameters,
            "is_active": True}
    if row:
        if row.get("command") != command or (row.get("parameters") or "") != parameters:
            api.call("PATCH", f"/api/core/streamprofiles/{row['id']}/", body)
        return row["id"]
    created = api.call("POST", "/api/core/streamprofiles/", body)
    return created["id"]


def stream_profile_id(rows, name: str) -> int:
    return next(row["id"] for row in rows if row.get("name") == name)


def is_hls(url: str) -> bool:
    value = url.lower()
    return ".m3u8" in value or ".mpd" in value


def is_youtube(url: str) -> bool:
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(host == value or host.endswith("." + value) for value in YTDLP_HOSTS)


def is_slate(url: str) -> bool:
    return urllib.parse.urlsplit(url).path.endswith("/slate.ts")


def read_source(source: str) -> str:
    if source.startswith(("http://", "https://")):
        with urllib.request.urlopen(source, timeout=120) as response:
            return response.read().decode("utf-8", "replace")
    with open(source, encoding="utf-8") as handle:
        return handle.read()


def profile_for(url: str, headers: dict) -> tuple[str, str]:
    """Pick the profile that can play one stream URL."""
    if is_youtube(url):
        return YTDLP_PROFILE, "ytdlp"
    if url in headers:
        return HEADERS_PROFILE, "headers"
    if is_hls(url):
        return "Streamlink", "streamlink"
    return "FFmpeg", "ffmpeg"


def channel_profile(urls: list[str], headers: dict) -> tuple[str, str]:
    """Pick one profile for the whole channel stream chain.

    Dispatcharr currently applies the channel profile to every stream in the
    chain, so the chosen command must handle the widest stream class present:
    a non-HLS URL forces FFmpeg, and any per-stream header forces the header
    wrapper. YouTube URLs are excluded when another stream exists, because
    yt-dlp cannot play a plain HLS/TS alternate.
    """
    if urls and all(is_youtube(url) for url in urls):
        return YTDLP_PROFILE, "ytdlp"
    non_youtube = [url for url in urls if not is_youtube(url)]
    chain = non_youtube or urls
    has_headers = any(url in headers for url in chain)
    if any(not is_hls(url) for url in chain):
        if has_headers:
            return FFMPEG_HEADERS_PROFILE, "ffmpeg-headers"
        return "FFmpeg", "ffmpeg"
    if has_headers:
        return HEADERS_PROFILE, "headers"
    return "Streamlink", "streamlink"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--m3u-url", required=True)
    parser.add_argument("--headers-map", default="/data/import/config/stream-headers.json")
    parser.add_argument("--profiles", default="/data/import/config/stream-profiles.yml")
    parser.add_argument("--config", default="/data/import/config/config.yml")
    parser.add_argument("--referers", default="")
    args = parser.parse_args(argv)

    key = open(args.api_key_file, encoding="utf-8").read().strip()
    api = Api(args.api_url, key)
    text = read_source(args.m3u_url)
    referers = load_referers(args.referers)
    entries = list(manifest_entries(text))
    headers = {}
    if os.path.isfile(args.headers_map):
        try:
            payload = json.load(open(args.headers_map, encoding="utf-8")) or {}
            headers = {url: record for url, record in payload.items() if record}
        except (OSError, ValueError):
            headers = {}
    for entry in entries:
        rewritten = rewrite(entry["url"], referers)
        if entry["headers"] or rewritten != entry["url"]:
            record = dict(entry["headers"])
            if rewritten != entry["url"]:
                record["url"] = rewritten
            headers[entry["url"]] = record
    radio_ids = {entry["tvg_id"] for entry in entries if entry["is_radio"] and entry["tvg_id"]}

    os.makedirs(os.path.dirname(args.headers_map), exist_ok=True)
    with open(args.headers_map, "w", encoding="utf-8") as handle:
        json.dump(headers, handle, ensure_ascii=False, indent=1)

    definitions = (yaml.safe_load(open(args.profiles, encoding="utf-8")) or {}).get("profiles") or []
    if not definitions:
        sys.exit(f"{args.profiles}: `profiles` must be a non-empty list")
    ids = {}
    for definition in definitions:
        name = str(definition.get("name") or "").strip()
        if not name or not definition.get("command"):
            sys.exit(f"{args.profiles}: every profile needs a name and a command")
        ids[name] = ensure_profile(api, name, definition["command"],
                                   str(definition.get("parameters") or ""))
    headers_id = ids.get(HEADERS_PROFILE)
    ytdlp_id = ids.get(YTDLP_PROFILE)
    if headers_id is None or ytdlp_id is None:
        sys.exit(f"{args.profiles}: define {HEADERS_PROFILE!r} and {YTDLP_PROFILE!r}")
    overrides = {}
    provider_profiles = {}
    if args.config and os.path.isfile(args.config):
        payload = yaml.safe_load(open(args.config, encoding="utf-8")) or {}
        overrides = payload.get("stream_profile_overrides") or {}
        if not isinstance(overrides, dict):
            sys.exit(f"{args.config}: `stream_profile_overrides` must be a mapping")
        for provider in payload.get("providers") or []:
            stream_profile = str(provider.get("stream_profile") or "").strip()
            if stream_profile:
                provider_profiles[str(provider.get("name") or "")] = stream_profile
        unknown = sorted(({str(v) for v in overrides.values()}
                          | set(provider_profiles.values())) - set(ids))
        if unknown:
            sys.exit(f"{args.config}: unknown stream profile(s) {', '.join(unknown)}")
    profiles = api.rows("/api/core/streamprofiles/")
    streamlink_id = stream_profile_id(profiles, "Streamlink")
    ffmpeg_id = stream_profile_id(profiles, "FFmpeg")

    stream_rows = {row["id"]: row
                   for row in api.rows("/api/channels/streams/?page_size=10000")}
    accounts = {row["id"]: str(row.get("name") or "")
                for row in api.rows("/api/m3u/accounts/")}
    channels = api.rows(f"/api/channels/channels/?page_size=10000&visibility_filter=all")
    counts = {"headers": 0, "ytdlp": 0, "streamlink": 0, "ffmpeg": 0,
              "ffmpeg-headers": 0, "provider": 0, "override": 0, "radio": 0,
              "streamlink+guarded": 0, "ffmpeg+guarded": 0,
              "ffmpeg-headers+guarded": 0, "provider+guarded": 0,
              "headers+guarded": 0, "ytdlp+guarded": 0,
              "override+guarded": 0}

    def assign(channel):
        chain = []
        provider_profile = ""
        for stream_id in channel.get("streams") or []:
            row = stream_rows.get(stream_id) or {}
            url = str(row.get("url") or "")
            if not url or str(row.get("name") or "") == SLATE_NAME or is_slate(url):
                continue
            chain.append(url)
            account = accounts.get(row.get("m3u_account"))
            if not provider_profile and account in provider_profiles:
                provider_profile = provider_profiles[account]
        tvg_id = str(channel.get("tvg_id") or "").strip()
        body = {}
        kind = ""
        if chain:
            override = overrides.get(tvg_id)
            if override:
                name = str(override)
                kind = "override"
            elif provider_profile:
                name = provider_profile
                kind = "provider"
            else:
                name, kind = channel_profile(chain, headers)
            guarded = GUARDED.get(name)
            if guarded and guarded in ids:
                name = guarded
                kind = f"{kind}+guarded"
            target = ids.get(name) or {"Streamlink": streamlink_id,
                                       "FFmpeg": ffmpeg_id,
                                       HEADERS_PROFILE: headers_id,
                                       FFMPEG_HEADERS_PROFILE: ffmpeg_id}[name]
            if channel.get("stream_profile_id") != target:
                body["stream_profile_id"] = target
        radio = tvg_id in radio_ids or "radio" in str(channel.get("name") or "").lower()
        radio_changed = bool(radio and not channel.get("is_radio"))
        if radio_changed:
            body["is_radio"] = True
        if body:
            api.call("PATCH", f"/api/channels/channels/{channel['id']}/", body)
        return {"patched": bool(body), "kind": kind, "radio": radio_changed}

    changed = 0
    with ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(assign, channel) for channel in channels]
        for index, future in enumerate(as_completed(futures), 1):
            outcome = future.result()
            if outcome["kind"]:
                counts[outcome["kind"]] += 1
            counts["radio"] += 1 if outcome["radio"] else 0
            changed += 1 if outcome["patched"] else 0
            if index % 1000 == 0:
                print(f"{index}/{len(channels)} changed={changed}", file=sys.stderr, flush=True)
    print(json.dumps({"channels": len(channels), "changed": changed,
                      "headers_map": len(headers), **counts}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
