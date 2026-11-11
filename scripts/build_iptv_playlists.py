#!/usr/bin/env python3
"""Regenerate the base, country, country/category and language playlists, the
EPG grab list and (optionally) the honk routing fragment from catalog.yml.

The country scheme follows the iptv-org categories: every category except the
excluded ones becomes one playlist per country bucket (``lineup_countries`` as a
list, everything else in ``Others``, or one bucket per country code with
``all``). ``lineup_languages`` adds one flat playlist per language code and
``lineup_min_channels`` drops the long tail. Channels keep their catalog
``tvg_id`` so the guide can match them; the deploy points the ones without a
guide entry at an empty guide source instead of letting Dispatcharr invent
programmes.

With ``--honk-out`` the same run also derives the per-country egress fragment
for honk: every stream host whose channels all resolve to one country code is
routed to the honk group of that name. Countries without a group stay on honk's
routing fallback, because a rule that names an unknown group makes honk reject
the whole configuration.

Run through `make iptv-playlists HOST=<hostname>`; the target uses the pinned
Ansible venv Python, which provides PyYAML.
"""
import argparse
import glob
import ipaddress
import json
import os
import re
import sys
from collections import defaultdict
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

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


def _skip_quoted(text, index):
    quote = text[index]
    cursor = index + 1
    while cursor < len(text) and text[cursor] != quote:
        if text[cursor] == "\\":
            cursor += 1
        cursor += 1
    return min(cursor + 1, len(text))


def strip_comment(line):
    """Drop a honk comment, keeping ``#`` inside quoted values."""
    kept = []
    quote = None
    for char in line:
        if quote:
            kept.append(char)
            if char == quote:
                quote = None
        elif char in "'\"":
            quote = char
            kept.append(char)
        elif char == "#":
            break
        else:
            kept.append(char)
    return "".join(kept)


def config_blocks(text, keyword):
    """Return the bodies of the top-level ``keyword { ... }`` blocks."""
    blocks = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char == "#":
            newline = text.find("\n", index)
            index = length if newline < 0 else newline
            continue
        if char in "'\"":
            index = _skip_quoted(text, index)
            continue
        if text.startswith(keyword, index) and (
            index == 0 or not (text[index - 1].isalnum() or text[index - 1] in "_.")
        ):
            cursor = index + len(keyword)
            while cursor < length and text[cursor].isspace():
                cursor += 1
            if cursor < length and text[cursor] == "{":
                body_start = cursor + 1
                depth = 0
                cursor = body_start
                while cursor < length:
                    char = text[cursor]
                    if char == "#":
                        newline = text.find("\n", cursor)
                        cursor = length if newline < 0 else newline
                        continue
                    if char in "'\"":
                        cursor = _skip_quoted(text, cursor)
                        continue
                    if char == "{":
                        depth += 1
                    elif char == "}":
                        if depth == 0:
                            blocks.append(text[body_start:cursor])
                            index = cursor + 1
                            break
                        depth -= 1
                    cursor += 1
                else:
                    break
                continue
        index += 1
    return blocks


def include_entries(text):
    entries = []
    for body in config_blocks(text, "include"):
        for line in body.splitlines():
            for match in re.finditer(r"'([^']*)'|\"([^\"]*)\"|(\S+)", strip_comment(line)):
                parts = [part for part in match.groups() if part is not None]
                if parts:
                    entries.append(parts[0])
    return entries


def config_texts(path):
    """The entry configuration and every file it includes, recursively."""
    root = os.path.abspath(path)
    seen = set()
    texts = []

    def visit(current):
        real = os.path.realpath(current)
        if real in seen or not os.path.isfile(real):
            return
        seen.add(real)
        with open(real, encoding="utf-8") as handle:
            text = handle.read()
        texts.append(text)
        for entry in include_entries(text):
            pattern = entry if os.path.isabs(entry) else os.path.join(os.path.dirname(real), entry)
            for match in sorted(glob.glob(pattern)):
                visit(match)

    visit(root)
    return texts


def honk_groups_from_config(path):
    groups = set()
    for text in config_texts(path):
        for body in config_blocks(text, "group"):
            for line in body.splitlines():
                match = re.match(r"\s*([A-Za-z0-9_.:+-]+)\s*\{", strip_comment(line))
                if match:
                    groups.add(match.group(1))
    return groups


def honk_groups_from_api(url):
    """Read the live group names from a running honk's native API."""
    secret = os.environ.get("HONK_API_SECRET", "").strip()
    if not secret:
        raise SystemExit("HONK_API_SECRET is required for --honk-api.")
    request = Request(
        url.rstrip("/") + "/api/v1/groups",
        headers={"Authorization": f"Bearer {secret}", "Accept": "application/json"},
    )
    with urlopen(request, timeout=10) as response:
        payload = json.load(response)
    if isinstance(payload, dict):
        payload = payload.get("groups", [])
    return {item["name"] for item in payload if isinstance(item, dict) and item.get("name")}


def is_ip_address(value):
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def build_honk_routing(base, countries, groups, overrides):
    """Map every stream host to the country group that owns it.

    A host is routed only when all of its channels resolve to one country code
    with a configured group. A host shared by several countries, or owned by a
    country without a group, stays unset and keeps honk's routing fallback.
    """
    host_codes = defaultdict(set)
    for channel in base:
        host = (urlsplit(channel.get("url") or "").hostname or "").strip().lower()
        if host:
            host_codes[host].add(countries.code(channel))

    domains = defaultdict(set)
    ips = defaultdict(set)
    shared = {}
    for host, codes in host_codes.items():
        target = overrides.get(host)
        if target is None and len(codes) == 1:
            code = next(iter(codes))
            target = code if code in groups else None
        if target is None:
            if len(codes) > 1:
                shared[host] = sorted(codes)
            continue
        (ips if is_ip_address(host) else domains)[target].add(host)
    return domains, ips, shared


HONK_FRAGMENT_FORBIDDEN = (
    (re.compile(r"^\s*fallback\s*:", re.I | re.M),
     "a fallback (it silently overrides the entry file's fallback)"),
    (re.compile(r"\(\s*must\s*\)|\bmust_[a-z]+\b", re.I),
     "a (must) rule (must rules are only valid at the top of the entry file)"),
    (re.compile(r"^\s*(dns|global|subscription|group|api|experimental|include)\s*\{", re.I | re.M),
     "a section other than routing (fragments may only append routing rules)"),
)


def validate_honk_fragment(text):
    """Reject content a *-routing.dae extension must never carry.

    dae merges included sections after the entry file and treats ``fallback`` as
    a field, so a fragment that repeats it silently changes the entry's choice;
    a ``(must)`` rule appended after ordinary rules rejects the whole config;
    and a ``dns`` section is shadowed by the entry's earlier qname rules.
    """
    body = "\n".join(strip_comment(line) for line in text.splitlines())
    if body.count("routing {") > 1:
        raise SystemExit("honk fragment must contain at most one routing block")
    for pattern, reason in HONK_FRAGMENT_FORBIDDEN:
        if pattern.search(body):
            raise SystemExit(f"refusing to write honk fragment: it contains {reason}")


def write_honk_routing(path, domains, ips):
    lines = [
        GENERATED_MARKER,
        "# Per-country egress for the IPTV stream hosts. Include this file from the",
        "# honk entry configuration; hosts without a rule keep the routing fallback.",
        "# A target must name an existing group: an unknown one rejects the whole",
        "# configuration, so this file only lists groups that existed when it ran.",
    ]
    rules = []
    for group in sorted(domains):
        rules.append("    domain(")
        rules.extend(f"        full: {json.dumps(host, ensure_ascii=False)},"
                     for host in sorted(domains[group]))
        rules[-1] = rules[-1].rstrip(",")
        rules.append(f"    ) -> {group}")
    for group in sorted(ips):
        rules.append("    dip(")
        rules.extend(f"        {json.dumps(host) if ':' in host else host},"
                     for host in sorted(ips[group]))
        rules[-1] = rules[-1].rstrip(",")
        rules.append(f"    ) -> {group}")
    if rules:
        lines.append("routing {")
        lines.extend(rules)
        lines.append("}")
    text = "\n".join(lines) + "\n"
    validate_honk_fragment(text)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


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
    parser.add_argument("--honk-out", help="write the per-country honk routing fragment")
    parser.add_argument("--honk-config", help="honk entry configuration to read the groups from")
    parser.add_argument("--honk-api", help="running honk native API to read the groups from")
    parser.add_argument("--honk-groups", help="comma-separated group names")
    parser.add_argument("--strict", action="store_true",
                        help="fail on an override that names a missing group")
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

    if args.honk_out:
        if args.honk_api:
            honk_groups = honk_groups_from_api(args.honk_api)
        elif args.honk_config:
            honk_groups = honk_groups_from_config(args.honk_config)
        elif args.honk_groups:
            honk_groups = {group.strip() for group in args.honk_groups.split(",") if group.strip()}
        else:
            parser.error("--honk-out needs --honk-api, --honk-config or --honk-groups")
        if not honk_groups:
            raise SystemExit("no honk group found; refusing to write rules honk would reject")

        overrides = {str(host).strip().lower(): str(group).strip()
                     for host, group in (policy.get("egress_overrides") or {}).items()}
        missing = sorted({group for group in overrides.values() if group not in honk_groups})
        if missing:
            message = f"egress_overrides names unknown honk group(s): {', '.join(missing)}"
            if args.strict:
                raise SystemExit(message)
            print(f"warning: {message}; ignoring those overrides", file=sys.stderr)
            overrides = {host: group for host, group in overrides.items() if group in honk_groups}

        domains, ips, shared = build_honk_routing(base, countries, honk_groups, overrides)
        os.makedirs(os.path.dirname(os.path.abspath(args.honk_out)), exist_ok=True)
        write_honk_routing(args.honk_out, domains, ips)
        if not domains and not ips:
            print("warning: no stream host matched a honk country group; "
                  "check HONK_CONFIG/HONK_API/HONK_GROUPS", file=sys.stderr)
        routed_hosts = {host for hosts in domains.values() for host in hosts}
        routed_hosts |= {host for hosts in ips.values() for host in hosts}
        routed_channels = sum(
            1 for c in base
            if (urlsplit(c.get("url") or "").hostname or "").strip().lower() in routed_hosts
        )
        summary["honk"] = {
            "groups": sorted(honk_groups),
            "routed_domains": sum(len(hosts) for hosts in domains.values()),
            "routed_ips": sum(len(hosts) for hosts in ips.values()),
            "routed_channels": routed_channels,
            "fallback_channels": len(base) - routed_channels,
            "shared_hosts": len(shared),
            "shared_channels": sum(
                1 for c in base
                if (urlsplit(c.get("url") or "").hostname or "").strip().lower() in shared
            ),
            "codes_without_group": len({countries.code(c) for c in base
                                        if countries.code(c) not in honk_groups}),
        }

    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
