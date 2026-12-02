#!/usr/bin/env python3
"""Convert an M3U/M3U8 playlist into the project's metadata.yml schema.

Usage: import_m3u_metadata.py --m3u <path|url> --out metadata.yml
       [--country-code CN] [--country China] [--language Chinese]
       [--group General] [--group-map file|--group-map-json JSON]
       [--epg-site SITE] [--epg-lang LANG] [--epg-site-id-template TEMPLATE]
       [--epg-map file|--epg-map-json JSON]
       [--tvg-id-prefix PREFIX] [--name-source auto|display|tvg-name]
       [--include-non-http]

The converter is deliberately source-agnostic: it normalises the common M3U
attribute set into the fields ``build_iptv_playlists.py`` consumes. Country,
group, language and EPG are not present in most M3Us, so they are supplied by
the provider's ``metadata`` block in sources.yml (or the CLI flags); EPG can be
a default template and/or a per-channel map. An M3U without those inputs still
produces a playlist, with ``[XX]`` labels, one ``General`` group and no guide.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
import yaml

DEFAULT_TIMEOUT = 60
USER_AGENT = "docker-stack-iac-m3u-import/1.0"
PLACEHOLDER_NAMES = {"", "n/a", "na", "none", "null", "unknown", "未知",
                     "该频道节目单尚无", "无节目单", "无", "-"}
QUALITY_PATTERNS = (
    ("2160p", re.compile(r"(?:4K|UHD|2160[pi])", re.I)),
    ("1080p", re.compile(r"(?:FHD|1080[pi])", re.I)),
    ("720p", re.compile(r"(?<![A-Za-z])(?:HD|720p)(?![A-Za-z])", re.I)),
    ("576p", re.compile(r"(?<![A-Za-z])(?:SD|576[pi])(?![A-Za-z])", re.I)),
)
ATTR_RE = re.compile(r'([A-Za-z0-9_-]+)="([^"]*)"')


def read_source(location: str) -> str:
    if re.match(r"^https?://", location, re.I):
        request = urllib.request.Request(location, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=DEFAULT_TIMEOUT) as response:
                return response.read().decode("utf-8", errors="replace")
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            raise SystemExit(f"{location}: cannot fetch the M3U ({error})")
    try:
        return open(location, encoding="utf-8", errors="replace").read()
    except OSError as error:
        raise SystemExit(f"{location}: cannot read the M3U ({error})")


def split_extinf(line: str) -> tuple[str, str]:
    """Return (attribute text, display name) for one #EXTINF line.

    The display name starts at the first comma outside a quoted attribute, so a
    name that itself contains a comma survives.
    """
    body = line[len("#EXTINF:"):] if line.startswith("#EXTINF:") else line
    in_quote = False
    for index, char in enumerate(body):
        if char == '"':
            in_quote = not in_quote
        elif char == "," and not in_quote:
            return body[:index], body[index + 1:].strip()
    return body, ""


def parse_attrs(text: str) -> dict[str, str]:
    return {match.group(1).lower(): match.group(2) for match in ATTR_RE.finditer(text)}


def parse_m3u(text: str, include_non_http: bool) -> tuple[dict[str, str], list[dict]]:
    header: dict[str, str] = {}
    rows: list[dict] = []
    pending: dict | None = None
    pending_options: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.upper().startswith("#EXTM3U"):
            header = parse_attrs(line)
            continue
        if line.upper().startswith("#EXTINF"):
            attrs_text, display = split_extinf(line)
            pending = {"attrs": parse_attrs(attrs_text), "display": display}
            pending_options = {}
            continue
        if line.startswith("#"):
            if line.upper().startswith("#EXTVLCOPT:"):
                option = line.split(":", 1)[1]
                if "=" in option:
                    key, value = option.split("=", 1)
                    pending_options[key.strip().lower()] = value.strip()
            continue
        if pending is None:
            continue
        url = line
        if "|" in url:
            url, _, pipe = url.partition("|")
            for item in pipe.split("|"):
                if "=" in item:
                    key, value = item.split("=", 1)
                    pending_options[key.strip().lower()] = value.strip()
        if not url.lower().startswith(("http://", "https://")) and not include_non_http:
            pending = None
            continue
        rows.append({**pending, "url": url, "options": pending_options})
        pending = None
        pending_options = {}
    return header, rows


def slug(value: str) -> str:
    value = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff._-]+", "-", str(value or ""))
    return value.strip("-") or "channel"


def base_name(value: str) -> str:
    value = re.sub(r"\[[^\]]*\]", "", str(value or ""))
    value = re.sub(r"\((?:高清|超清|标清|4K|8K|HEVC|HDR|50FPS)[^)]*\)",
                   "", value, flags=re.I)
    value = re.sub(r"\b(?:4K|8K|UHD|FHD|HEVC|HDR|50FPS)\b", "", value, flags=re.I)
    return " ".join(value.split()).strip()


def quality_of(value: str) -> str | None:
    for quality, pattern in QUALITY_PATTERNS:
        if pattern.search(value or ""):
            return quality
    return None


def logo_url(value: str, base: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    if re.match(r"^https?://", value, re.I):
        return value
    if base:
        return base.rstrip("/") + "/" + value.lstrip("/")
    return value


def load_mapping(path: str | None, inline: str | None, label: str) -> dict:
    if path and inline:
        raise SystemExit(f"{label}: pass either the file or the JSON value, not both")
    if inline:
        try:
            value = json.loads(inline)
        except json.JSONDecodeError as error:
            raise SystemExit(f"{label}: invalid JSON ({error})")
        if not isinstance(value, dict):
            raise SystemExit(f"{label}: JSON must be a mapping")
        return value
    if path:
        try:
            value = yaml.safe_load(open(path, encoding="utf-8")) or {}
        except OSError as error:
            raise SystemExit(f"{label}: cannot read {path} ({error})")
        if not isinstance(value, dict):
            raise SystemExit(f"{label}: {path} must be a mapping")
        return value
    return {}


def channel_name(row: dict, reliable_tvg_names: set[str], source: str) -> str:
    tvg_name = (row["attrs"].get("tvg-name") or "").strip()
    display = (row["display"] or "").strip()
    if source == "display":
        return display or tvg_name
    if source == "tvg-name":
        return tvg_name or display
    if tvg_name and tvg_name.lower() not in PLACEHOLDER_NAMES and tvg_name in reliable_tvg_names:
        return tvg_name
    return display or tvg_name


def build_entries(rows: list[dict], args, group_map: dict, epg_map: dict,
                  logo_base: str) -> tuple[list[dict], dict]:
    tvg_name_counts: dict[str, set[str]] = {}
    for row in rows:
        tvg_name = (row["attrs"].get("tvg-name") or "").strip()
        display = (row["display"] or "").strip()
        if tvg_name and display:
            tvg_name_counts.setdefault(tvg_name, set()).add(display)
    reliable = {name for name, displays in tvg_name_counts.items()
                if len(displays) == 1 and name.lower() not in PLACEHOLDER_NAMES}

    entries: dict[str, dict] = {}
    order: list[str] = []
    merged = 0
    duplicate_urls = 0
    for row in rows:
        name = channel_name(row, reliable, args.name_source)
        if not name:
            continue
        raw_group = (row["attrs"].get("group-title") or "").strip()
        group = group_map.get(raw_group, raw_group) if raw_group else ""
        group = group or args.group or "General"
        tvg_id = (row["attrs"].get("tvg-id") or "").strip()
        if not tvg_id or tvg_id.lower() in PLACEHOLDER_NAMES:
            tvg_id = f"{args.tvg_id_prefix}{slug(base_name(name))}"
        key = tvg_id
        if key not in entries:
            quality = quality_of(name)
            logo = logo_url(row["attrs"].get("tvg-logo") or "", logo_base)
            language = (row["attrs"].get("tvg-language") or "").strip() or args.language
            epg = None
            mapped = epg_map.get(tvg_id) or epg_map.get(name)
            if mapped:
                epg = {
                    "site": mapped.get("site", ""),
                    "site_id": mapped.get("site_id", ""),
                    "lang": mapped.get("lang", args.epg_lang),
                }
            elif args.epg_site:
                try:
                    site_id = args.epg_site_id_template.format(
                        tvg_id=tvg_id, name=name, group=group)
                except (KeyError, IndexError) as error:
                    raise SystemExit(
                        f"epg site_id template {args.epg_site_id_template!r} "
                        f"cannot use {error}; supported placeholders: "
                        "{tvg_id}, {name}, {group}")
                epg = {
                    "site": args.epg_site,
                    "site_id": site_id,
                    "lang": args.epg_lang,
                }
            entries[key] = {
                "name": name,
                "tvg_id": tvg_id,
                "feed": "HD" if quality in ("2160p", "1080p", "720p") else "SD",
                "is_main_feed": True,
                "group": group,
                "country_code": args.country_code,
                "country": args.country,
                "language": language,
                "languages": [],
                "logo": logo,
                "streams": [],
                "epg": epg,
            }
            order.append(key)
        else:
            merged += 1
        stream = {
            "url": row["url"],
            "quality": quality_of(name),
            "labels": [],
            "referrer": row["options"].get("http-referrer")
            or row["options"].get("referer"),
            "user_agent": row["options"].get("http-user-agent")
            or row["options"].get("user-agent"),
            "title": name,
        }
        existing_urls = {item["url"] for item in entries[key]["streams"]}
        if stream["url"] not in existing_urls:
            entries[key]["streams"].append(stream)
        else:
            duplicate_urls += 1
        if not entries[key]["logo"]:
            entries[key]["logo"] = logo_url(row["attrs"].get("tvg-logo") or "", logo_base)
        if not entries[key]["language"] and args.language:
            entries[key]["language"] = args.language

    result = [entries[key] for key in order]
    summary = {
        "channels": len(result),
        "merged": merged,
        "duplicate_urls": duplicate_urls,
        "unique_tvg_ids": len({entry["tvg_id"] for entry in result}),
    }
    return result, summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--m3u", required=True, help="local path or http(s) URL")
    parser.add_argument("--out", required=True, help="metadata.yml output path")
    parser.add_argument("--country-code", default="")
    parser.add_argument("--country", default="")
    parser.add_argument("--language", default="")
    parser.add_argument("--group", default="General")
    parser.add_argument("--group-map", help="YAML mapping raw group -> metadata group")
    parser.add_argument("--group-map-json", help="the same mapping as JSON")
    parser.add_argument("--epg-site", default="")
    parser.add_argument("--epg-lang", default="en")
    parser.add_argument("--epg-site-id-template", default="{tvg_id}")
    parser.add_argument("--epg-map", help="YAML mapping tvg_id/name -> {site,site_id,lang}")
    parser.add_argument("--epg-map-json", help="the same mapping as JSON")
    parser.add_argument("--tvg-id-prefix", default="")
    parser.add_argument("--name-source", choices=("auto", "display", "tvg-name"),
                        default="auto")
    parser.add_argument("--include-non-http", action="store_true")
    args = parser.parse_args(argv)

    text = read_source(args.m3u)
    header, rows = parse_m3u(text, args.include_non_http)
    if not rows:
        raise SystemExit(f"{args.m3u}: no usable #EXTINF entries")
    group_map = load_mapping(args.group_map, args.group_map_json, "group-map")
    epg_map = load_mapping(args.epg_map, args.epg_map_json, "epg-map")
    logo_base = header.get("url-logos") or header.get("url-logo") or ""
    entries, summary = build_entries(rows, args, group_map, epg_map, logo_base)
    if not entries:
        raise SystemExit(f"{args.m3u}: every entry was empty or unsupported")
    with open(args.out, "w", encoding="utf-8") as handle:
        yaml.safe_dump(entries, handle, allow_unicode=True, sort_keys=False,
                       default_flow_style=False, width=4096)
    summary.update({"input_entries": len(rows), "out": args.out})
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
