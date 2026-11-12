#!/usr/bin/env python3
"""Regenerate the base, country, country/category and language playlists and the
EPG grab list from catalog.yml.

The country scheme follows the iptv-org categories: every category except the
excluded ones becomes one playlist per country bucket (``lineup_countries`` as a
list, everything else in ``Others``, or one bucket per country code with
``all``). ``lineup_languages`` adds one flat playlist per language code and
``lineup_min_channels`` drops the long tail. Channels keep their catalog
``tvg_id`` so the guide can match them; the deploy points the ones without a
guide entry at an empty guide source instead of letting Dispatcharr invent
programmes.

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
ALL = "all"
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


def channel_language_codes(channel):
    """The language codes of the feed behind the channel's selected stream.

    The catalog stores the ISO 639-3 codes in ``languages``; when the field is
    absent, the display name is slugged.
    """
    values = channel.get("languages")
    if isinstance(values, str):
        values = [values]
    codes = [slug(value) for value in values or [] if str(value).strip()]
    if codes:
        return codes
    display = (channel.get("language") or "").strip()
    return [slug(display)] if display else ["undefined"]


def resolve_scopes(policy):
    """Resolve the country, category and language lineup scopes."""
    countries = policy.get("lineup_countries")
    if countries is None:
        country_mode = list(NAMED_COUNTRIES)
    elif isinstance(countries, str) and countries.strip().lower() == ALL:
        country_mode = ALL
    elif isinstance(countries, list):
        country_mode = [str(code).strip().upper() for code in countries if str(code).strip()]
    else:
        raise SystemExit("lineup_countries must be a list of codes or 'all'.")

    categories = policy.get("lineup_category_countries")
    if categories is None:
        categories = (list(country_mode) + [OTHERS]
                      if country_mode != ALL and country_mode else [])
    elif isinstance(categories, str):
        categories = [value.strip() for value in categories.split(",") if value.strip()]
    else:
        categories = [str(value).strip() for value in categories if str(value).strip()]
    categories = [OTHERS if value.upper() == OTHERS.upper() else value.upper()
                  for value in categories]

    languages = policy.get("lineup_languages")
    if languages is None:
        language_mode = []
    elif isinstance(languages, str) and languages.strip().lower() == ALL:
        language_mode = ALL
    elif isinstance(languages, list):
        language_mode = [slug(value) for value in languages if str(value).strip()]
    else:
        raise SystemExit("lineup_languages must be a list of codes or 'all'.")

    try:
        min_channels = max(1, int(policy.get("lineup_min_channels", 1)))
    except (TypeError, ValueError):
        raise SystemExit("lineup_min_channels must be an integer.")
    return country_mode, categories, language_mode, min_channels


def country_lineups(base, countries, country_mode, category_codes, min_channels):
    """Country lineups plus the country/category lineups for the named buckets."""
    if country_mode != ALL and not country_mode:
        return []
    if country_mode == ALL:
        named = []
        by_bucket = defaultdict(list)
        for channel in base:
            code = countries.code(channel)
            by_bucket[OTHERS if code == "XX" else code].append(channel)
    else:
        named = country_mode
        by_bucket = defaultdict(list)
        for channel in base:
            by_bucket[country_bucket(countries.code(channel), named)].append(channel)

    lineups = []
    for bucket in sorted(by_bucket, key=lambda value: bucket_key(value, named)):
        items = by_bucket[bucket]
        if len(items) < min_channels:
            continue
        lineups.append((bucket, f"playlist-{slug(bucket)}.yml", items,
                        f"country {bucket}"))

    for bucket in sorted(set(category_codes), key=lambda value: bucket_key(value, named)):
        by_combo = defaultdict(list)
        for channel in by_bucket.get(bucket, []):
            by_combo[channel.get("group") or "Undefined"].append(channel)
        for category in sorted(by_combo, key=cat_key):
            items = by_combo[category]
            if len(items) < min_channels:
                continue
            lineups.append((
                f"{bucket}.{category}",
                f"playlist-{slug(bucket)}-{slug(category)}.yml",
                items,
                f"country {bucket}, category {category}",
            ))
    return lineups


def language_lineups(base, language_mode, min_channels):
    """One flat lineup per language code; a multilingual channel appears in each."""
    if not language_mode:
        return []
    by_language = defaultdict(list)
    for channel in base:
        for code in sorted(set(channel_language_codes(channel))):
            by_language[code].append(channel)
    if language_mode != ALL:
        wanted = set(language_mode)
        by_language = {code: items for code, items in by_language.items()
                       if code in wanted}
    lineups = []
    for code in sorted(by_language):
        items = by_language[code]
        if len(items) < min_channels:
            continue
        lineups.append((f"lang-{code}", f"playlist-lang-{slug(code)}.yml", items,
                        f"language {code}"))
    return lineups


def build_lineups(base, countries, policy):
    country_mode, category_codes, language_mode, min_channels = resolve_scopes(policy)
    return (country_lineups(base, countries, country_mode, category_codes, min_channels)
            + language_lineups(base, language_mode, min_channels))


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
    """Remove generated playlist files that are not part of this run."""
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


def supported_stream(url):
    """Dispatcharr imports HTTP(S) streams; other schemes cannot become channels."""
    return str(url or "").strip().lower().startswith(("http://", "https://"))


def load_dead_channels(path):
    """The tvg ids the checker marked dead; a missing file prunes nothing."""
    if not path or not os.path.isfile(path):
        return set()
    with open(path, encoding="utf-8") as handle:
        payload = yaml.safe_load(handle) or []
    if isinstance(payload, dict):
        payload = payload.get("channels") or []
    dead = set()
    for entry in payload:
        if isinstance(entry, dict):
            value = entry.get("tvg_id") or entry.get("id")
        else:
            value = entry
        if value:
            dead.add(str(value).strip())
    return dead


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--catalog", required=True)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--epg-out", required=True)
    parser.add_argument("--dead-channels", help="checker denylist; defaults to <out-dir>/dead-channels.yml")
    args = parser.parse_args()

    catalog = yaml.safe_load(open(args.catalog)) or []
    policy = yaml.safe_load(open(args.policy)) or {}
    excluded = set(policy.get("exclude_categories") or EXCLUDED_CATEGORIES)

    countries = CountryIndex(catalog)
    base = [c for c in catalog
            if c.get("group") not in excluded and supported_stream(c.get("url"))]
    unsupported = sum(1 for c in catalog
                      if c.get("group") not in excluded and not supported_stream(c.get("url")))
    dead_path = args.dead_channels or os.path.join(args.out_dir, "dead-channels.yml")
    dead = load_dead_channels(dead_path)
    alive = [c for c in base if c.get("tvg_id") not in dead]
    lineups = [("usable", "playlist-usable.yml", alive, "all usable channels")]
    lineups += build_lineups(alive, countries, policy)
    os.makedirs(args.out_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.epg_out)), exist_ok=True)

    header = [
        GENERATED_MARKER,
        "# One entry per channel; `url` is the selected upstream stream.",
    ]
    written = {"playlist-all.yml", "lineups.yml"}
    write_playlist(os.path.join(args.out_dir, "playlist-all.yml"), base, header,
                   countries, numbered=True)
    for profile, filename, items, scope in lineups:
        write_playlist(
            os.path.join(args.out_dir, filename),
            items,
            header + [f"# Lineup {profile}: {scope}."],
            countries,
        )
        written.add(filename)

    lineup_map = {profile: filename for profile, filename, _, _ in lineups}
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
        "unsupported_streams": unsupported,
        "dead_channels": len({c.get("tvg_id") for c in base} & dead),
        "usable": len(alive),
        "lineups": len(lineups),
        "epg_channels": len(epg),
        "no_guide_channels": sum(1 for c in base if not c.get("epg")),
    }

    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
