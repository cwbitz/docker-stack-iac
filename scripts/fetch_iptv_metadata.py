#!/usr/bin/env python3
"""Build the provider metadata from the iptv-org API.

Usage: fetch_iptv_metadata.py [--api-base URL] [--excluded-categories LIST]
                              [--epg-sites LIST] --out metadata.yml

One entry per (channel, feed): an iptv-org feed is its own channel identity
(`tvg_id = <channel>@<feed>`), with its own language, broadcast area and guide,
so feeds never share an entry. Every stream of that channel/feed is kept under
`streams`, and the publisher picks the primary one.

A channel's country is the feed's country when the feed id names one, otherwise
the channel's own country. Feed ids double as quality/region labels (`SD`,
`East`, `Arabic`, `LatinAmerica`), so only a real country id or name counts.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request

import yaml

DEFAULT_API = "https://iptv-org.github.io/api"
DEFAULT_EXCLUDED = "Interactive,Religious,Shop,XXX"
# Feed ids that are quality/format labels, never countries ("SD" is also Sudan).
LABEL_FEEDS = {"SD", "HD", "FHD", "UHD", "4K", "8K", "720p", "1080p", "480p", "576p"}
PREFERRED_EPG_SITES = ("i.mjh.nz",)
API_FILES = ("channels", "streams", "feeds", "guides", "logos", "languages",
             "countries", "categories", "blocklist")


def load_api(api_base):
    data = {}
    for name in API_FILES:
        url = f"{api_base.rstrip('/')}/{name}.json"
        with urllib.request.urlopen(url, timeout=120) as response:
            data[name] = json.load(response)
    return data


def supported_stream(url):
    return str(url or "").strip().lower().startswith(("http://", "https://"))


def feed_country(feed_id, countries_by_code, countries_by_name):
    """The country a feed id names, or None when it is only a label."""
    if not feed_id or feed_id.upper() in LABEL_FEEDS:
        return None
    if feed_id in countries_by_code:
        return feed_id
    return countries_by_name.get(feed_id.casefold())


def pick_logo(logos, channel_id, feed_id):
    candidates = list(logos.get(channel_id) or [])
    if not candidates:
        return ""
    candidates.sort(
        key=lambda row: (
            row.get("feed") == feed_id,
            row.get("in_use") is True,
            (row.get("width") or 0) * (row.get("height") or 0),
            row.get("url") or "",
        ),
        reverse=True,
    )
    return candidates[0].get("url") or ""


def pick_guide(guides, channel_id, feed_id, allowed_sites):
    candidates = list(guides.get((channel_id, feed_id)) or [])
    if allowed_sites:
        candidates = [row for row in candidates if row.get("site") in allowed_sites]
    if not candidates:
        return None
    candidates.sort(
        key=lambda row: (
            PREFERRED_EPG_SITES.index(row["site"]) if row.get("site") in PREFERRED_EPG_SITES
            else len(PREFERRED_EPG_SITES),
            row.get("site") or "",
            row.get("site_id") or "",
        )
    )
    row = candidates[0]
    return {"site": row.get("site"), "site_id": row.get("site_id"),
            "lang": row.get("lang") or "en"}


def build(api, excluded, allowed_sites):
    countries = {row["code"]: row for row in api["countries"]}
    countries_by_name = {row["name"].casefold(): row["code"] for row in api["countries"]}
    languages = {row["code"]: row["name"] for row in api["languages"]}
    categories = {row["id"]: row["name"] for row in api["categories"]}
    blocked = {row.get("channel") for row in api["blocklist"]}
    feeds = {(row["channel"], row["id"]): row for row in api["feeds"]}
    channels = {row["id"]: row for row in api["channels"]}
    logos = {}
    for row in api["logos"]:
        logos.setdefault(row.get("channel"), []).append(row)
    guides = {}
    for row in api["guides"]:
        guides.setdefault((row.get("channel"), row.get("feed")), []).append(row)

    streams = {}
    for row in api["streams"]:
        channel_id = row.get("channel")
        if not channel_id or not supported_stream(row.get("url")):
            continue
        streams.setdefault((channel_id, row.get("feed")), []).append(row)

    entries = []
    for (channel_id, feed_id), rows in sorted(streams.items()):
        channel = channels.get(channel_id)
        if channel is None or channel.get("closed") or channel.get("is_nsfw"):
            continue
        if channel_id in blocked:
            continue
        groups = [categories.get(c, c) for c in channel.get("categories") or []]
        groups = [g for g in groups if g not in excluded]
        if not groups and channel.get("categories"):
            continue
        feed = feeds.get((channel_id, feed_id)) or {}
        country_code = feed_country(feed_id, countries, countries_by_name) \
            or channel.get("country")
        if country_code not in countries:
            continue
        feed_languages = [code for code in feed.get("languages") or [] if code in languages]
        is_main = bool(feed.get("is_main"))
        name = channel["name"]
        if not is_main and feed.get("name"):
            name = f"{name} {feed['name']}"
        entries.append({
            "name": name,
            "tvg_id": f"{channel_id}@{feed_id}" if feed_id else channel_id,
            "feed": feed_id,
            "is_main_feed": is_main,
            "group": groups[0] if groups else "Undefined",
            "country_code": country_code,
            "country": countries[country_code]["name"],
            "language": languages.get(feed_languages[0]) if feed_languages else "",
            "languages": feed_languages,
            "logo": pick_logo(logos, channel_id, feed_id),
            "streams": [
                {"url": row["url"], "quality": row.get("quality"),
                 "labels": row.get("labels") or [], "referrer": row.get("referrer"),
                 "user_agent": row.get("user_agent"), "title": row.get("title")}
                for row in rows
            ],
            "epg": pick_guide(guides, channel_id, feed_id, allowed_sites),
        })
    entries.sort(key=lambda entry: (entry["name"].casefold(), entry["tvg_id"]))
    return entries


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-base", default=DEFAULT_API)
    parser.add_argument("--excluded-categories", default=DEFAULT_EXCLUDED)
    parser.add_argument("--epg-sites", default="")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    excluded = {name.strip() for name in args.excluded_categories.split(",") if name.strip()}
    allowed_sites = {name.strip() for name in args.epg_sites.split(",") if name.strip()}
    entries = build(load_api(args.api_base), excluded, allowed_sites)
    with open(args.out, "w", encoding="utf-8") as handle:
        yaml.safe_dump(entries, handle, allow_unicode=True, sort_keys=False,
                       default_flow_style=False, width=4096)
    print(json.dumps({"channels": len({e["tvg_id"].split("@")[0] for e in entries}),
                      "entries": len(entries),
                      "streams": sum(len(e["streams"]) for e in entries),
                      "with_guide": sum(1 for e in entries if e["epg"])}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
