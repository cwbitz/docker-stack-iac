#!/usr/bin/env python3
"""Regenerate the per-category/per-country playlists, the base playlist and the
EPG grab list from catalog.yml.

The scheme follows the iptv-org categories: every category except the excluded
ones becomes one playlist per country bucket (the named countries, everything
else in ``Others``). Channels keep their catalog ``tvg_id`` so the guide can
match them; the deploy points the ones without a guide entry at an empty guide
source instead of letting Dispatcharr invent programmes.

Run through `make iptv-playlists HOST=<hostname>`; the target uses the pinned
Ansible venv Python, which provides PyYAML.
"""
import argparse
import json
import os
import re
from collections import defaultdict

try:
    import yaml
except ImportError:  # pragma: no cover - operator hint
    raise SystemExit(
        "PyYAML is required; run via `make iptv-playlists HOST=<hostname>` "
        "or the Ansible venv Python."
    )

CAT_ORDER = [
    "General", "News", "Entertainment", "Movies", "Series", "Sports", "Kids",
    "Music", "Documentary", "Culture", "Comedy", "Animation", "Education",
    "Lifestyle", "Classic", "Business", "Travel", "Family", "Cooking",
    "Outdoor", "Science", "Auto", "Public", "Legislative", "Weather", "Relax",
    "Interactive", "Undefined",
]
NAMED_COUNTRIES = [
    "AU", "BE", "CA", "CN", "FR", "DE", "HK", "IT", "JP", "NL", "KR", "ES",
    "TH", "TW", "UK", "US", "AE",
]
EXCLUDED_CATEGORIES = ["Interactive", "Religious", "Shop", "XXX"]
OTHERS = "Others"
GENERATED_MARKER = "# Generated from catalog.yml and playlist-policy.yml - do not edit by hand."


def cat_key(c):
    return (CAT_ORDER.index(c) if c in CAT_ORDER else 99, c)


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")


def country_bucket(country_code, named):
    code = (country_code or "").strip().upper()
    return code if code in named else OTHERS


class CountryIndex:
    """Resolve the country a channel belongs to.

    Three signals, strongest first: a country named at the start or the end of
    the channel name (the brand states where it belongs), the regional feed in
    the channel id (`RTRPlaneta.ru@US`), and finally the country iptv-org
    registers the channel under. A registered country is the licence country,
    so a UK-licensed channel aimed at another market is labelled for that market
    when its name says so.
    """

    QUALITY_FEEDS = {"SD", "HD", "FHD", "UHD", "4K", "8K"}
    ALIASES = {
        "czechia": "CZ",
        "czechrepublic": "CZ",
        "unitedstates": "US",
        "unitedstatesofamerica": "US",
        "usa": "US",
        "unitedkingdom": "UK",
        "greatbritain": "UK",
        "unitedarabemirates": "AE",
        "uae": "AE",
        "turkiye": "TR",
        "turkey": "TR",
        "russianfederation": "RU",
        "russia": "RU",
        "southkorea": "KR",
        "republicofkorea": "KR",
        "vietnam": "VN",
        "viet nam": "VN",
        "ivorycoast": "CI",
        "myanmar": "MM",
        "burma": "MM",
    }

    def __init__(self, catalog):
        self.name_to_code = {}
        self.code_to_name = {}
        self.codes = set()
        for channel in catalog:
            name = (channel.get("country") or "").strip()
            code = (channel.get("country_code") or "").strip().upper()
            if not code:
                continue
            self.codes.add(code)
            if name:
                self.name_to_code.setdefault(name.lower(), code)
                self.code_to_name.setdefault(code, name)
        for alias, code in self.ALIASES.items():
            self.name_to_code.setdefault(alias, code)

    def name_code(self, name):
        words = re.findall(r"[a-z0-9]+", (name or "").lower())
        if not words:
            return None
        best = None
        for country_name, code in self.name_to_code.items():
            tokens = re.findall(r"[a-z0-9]+", country_name)
            if not tokens:
                continue
            if words[:len(tokens)] == tokens or words[-len(tokens):] == tokens:
                if best is None or len(tokens) > best[1]:
                    best = (code, len(tokens))
        return best[0] if best else None

    def code(self, channel):
        named = self.name_code(channel.get("name"))
        if named:
            return named
        tvg_id = channel.get("tvg_id") or ""
        if "@" in tvg_id:
            feed = tvg_id.split("@", 1)[1].strip()
            if feed and feed.upper() not in self.QUALITY_FEEDS:
                if feed.lower() in self.name_to_code:
                    return self.name_to_code[feed.lower()]
                if len(feed) == 2 and feed.upper() in self.codes:
                    return feed.upper()
        return (channel.get("country_code") or "").strip().upper() or "XX"

    def name(self, channel):
        code = self.code(channel)
        if code == (channel.get("country_code") or "").strip().upper():
            return channel["country"]
        return self.code_to_name.get(code, channel["country"])


def channel_label(channel, countries):
    return f"{channel['name']} ({countries.code(channel)})"


def channel_tvg_id(channel):
    return channel["tvg_id"]


def bucket_key(bucket, named):
    rank = named.index(bucket) if bucket in named else len(named)
    return (bucket == OTHERS, rank, bucket)


def partition(catalog, named, excluded, countries):
    """Split the catalog into the base set and the country/category lineups.

    Each lineup is ``(profile, file, items, bucket, category)`` with
    ``category=None`` for a country-only lineup.
    """
    base = [c for c in catalog if c.get("group") not in excluded]
    by_bucket = defaultdict(list)
    by_combo = defaultdict(list)
    for channel in base:
        bucket = country_bucket(countries.code(channel), named)
        by_bucket[bucket].append(channel)
        by_combo[(bucket, channel.get("group") or "Undefined")].append(channel)

    lineups = []
    for bucket in sorted(by_bucket, key=lambda value: bucket_key(value, named)):
        lineups.append((
            bucket,
            f"playlist-{slug(bucket)}.yml",
            by_bucket[bucket],
            bucket,
            None,
        ))
    for bucket, category in sorted(
        by_combo, key=lambda key: (bucket_key(key[0], named), cat_key(key[1]))
    ):
        lineups.append((
            f"{bucket}.{category}",
            f"playlist-{slug(bucket)}-{slug(category)}.yml",
            by_combo[(bucket, category)],
            bucket,
            category,
        ))
    return base, lineups


def natural_key(value):
    """Sort keys that compare digit runs numerically (CCTV 4 before CCTV 12)."""
    parts = re.split(r"(\d+)", value)
    return [(0, int(part)) if part.isdigit() else (1, part.casefold())
            for part in parts if part]


def channel_sort_key(channel, countries):
    return (natural_key(re.sub(r"^[^0-9A-Za-z]+", "", channel_label(channel, countries))),
            channel_tvg_id(channel))


def write_playlist(path, items, header, countries, numbered=False):
    lines = list(header)
    lines.append("channels:")
    ordered = sorted(items, key=lambda channel: channel_sort_key(channel, countries))
    for index, c in enumerate(ordered, start=1):
        lines.append(f"  - name: {json.dumps(channel_label(c, countries), ensure_ascii=False)}")
        if numbered:
            lines.append(f"    chno: {index}")
        lines.append(f"    tvg_id: {json.dumps(channel_tvg_id(c), ensure_ascii=False)}")
        lines.append(f"    group: {json.dumps(c['group'], ensure_ascii=False)}")
        lines.append(f"    country: {json.dumps(countries.name(c), ensure_ascii=False)}")
        lines.append(f"    language: {json.dumps(c['language'], ensure_ascii=False)}")
        if c.get("logo"):
            lines.append(f"    logo: {json.dumps(c['logo'], ensure_ascii=False)}")
        lines.append(f"    url: {json.dumps(c['url'], ensure_ascii=False)}")
    open(path, "w").write("\n".join(lines) + "\n")


def prune_generated(out_dir, keep):
    """Remove previously generated playlist files that this run did not rewrite."""
    for name in sorted(os.listdir(out_dir)):
        if not (name.endswith(".yml") and (name.startswith("playlist-") or name == "lineups.yml")):
            continue
        if name in keep:
            continue
        path = os.path.join(out_dir, name)
        try:
            with open(path, encoding="utf-8") as handle:
                first = handle.readline().rstrip("\n")
        except OSError:
            continue
        if first == GENERATED_MARKER:
            os.remove(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--epg-out", required=True)
    args = parser.parse_args()

    catalog = yaml.safe_load(open(args.catalog)) or []
    policy = yaml.safe_load(open(args.policy)) or {}
    named = [str(code).strip().upper()
             for code in policy.get("lineup_countries") or NAMED_COUNTRIES]
    excluded = set(policy.get("exclude_categories") or EXCLUDED_CATEGORIES)

    countries = CountryIndex(catalog)
    base, lineups = partition(catalog, named, excluded, countries)
    os.makedirs(args.out_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.epg_out)), exist_ok=True)

    header = [
        GENERATED_MARKER,
        "# One entry per channel; `url` is the best working stream for this network.",
    ]
    written = {"playlist-all.yml", "lineups.yml"}
    write_playlist(os.path.join(args.out_dir, "playlist-all.yml"), base, header,
                   countries, numbered=True)
    for profile, filename, items, bucket, category in lineups:
        scope = f"country {bucket}" if category is None else f"country {bucket}, category {category}"
        write_playlist(
            os.path.join(args.out_dir, filename),
            items,
            header + [f"# Lineup {profile}: {scope}."],
            countries,
        )
        written.add(filename)

    lineup_map = {profile: filename for profile, filename, _, _, _ in lineups}
    open(os.path.join(args.out_dir, "lineups.yml"), "w").write(
        GENERATED_MARKER + "\n"
        "# Lineup key to playlist file; the deploy prefixes each key with the account\n"
        "# name and creates one profile per entry.\n"
        + yaml.safe_dump({"lineups": lineup_map}, allow_unicode=True, sort_keys=True,
                         default_flow_style=False)
    )

    epg = []
    for c in base:
        if not c.get("epg"):
            continue
        epg.append({
            "xmltv_id": c["tvg_id"],
            "site": c["epg"]["site"],
            "site_id": c["epg"].get("site_id", ""),
            "lang": c["epg"].get("lang", "en"),
            "name": channel_label(c, countries),
            "country": countries.name(c),
            "language": c["language"],
            "group": c["group"],
        })
    epg_header = ("# EPG grab list for the base playlist. Generated from catalog.yml and\n"
                  "# playlist-policy.yml; only channels with an iptv-org/epg site are listed.\n")
    open(args.epg_out, "w").write(
        epg_header + yaml.safe_dump(epg, allow_unicode=True, sort_keys=False,
                                    default_flow_style=False))

    prune_generated(args.out_dir, written)

    summary = {
        "catalog": len(catalog),
        "base": len(base),
        "excluded": sorted(excluded),
        "lineups": len(lineups),
        "epg_channels": len(epg),
        "no_guide_channels": sum(1 for c in base if not c.get("epg")),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
