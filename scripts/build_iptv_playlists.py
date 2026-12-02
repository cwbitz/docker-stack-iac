#!/usr/bin/env python3
"""Regenerate the base, country and country/category playlists and the EPG grab
list from metadata.yml.

The country scheme follows the iptv-org categories: every category except the
excluded ones becomes one playlist per country bucket (``country_lineups`` as a
list, everything else in ``Others``, or one bucket per country code with
``all``). ``country_category_lineups`` selects the country buckets that get
category lineups and the categories to keep in them; every bucket keeps its own
lineup, however few channels it holds. Channels keep their metadata ``tvg_id`` so
the deploy maps the guide by exact id; a channel without a guide entry keeps no
EPG assignment.

Every playlist is written under the provider's ``playlists/`` directory; the base
is ``playlist-00.yml``. Run through `HOST=<hostname> scripts/apps/iptv.sh
playlists` or the deploy's ``iptv_data_tasks``, both with a Python that provides
PyYAML.
"""
import argparse
import ipaddress
import json
import os
import re
import sys
import urllib.parse
from collections import defaultdict
from datetime import date, datetime, timezone

try:
    import yaml
except ImportError:  # pragma: no cover - operator hint
    raise SystemExit(
        "PyYAML is required; run via `HOST=<hostname> scripts/apps/iptv.sh "
        "playlists` or the Ansible venv Python."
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
PLAYLIST_DIR = "playlists"
LEGACY_PLAYLIST_DIRS = ("playlist",)
BASE_PLAYLIST = "playlist-00.yml"
MANIFEST = "lineups.yml"
LANGUAGES = "languages.yml"
GENERATED_MARKER = "# Generated from metadata.yml and playlist-policy.yml - do not edit by hand."


def cat_key(c):
    return (CAT_ORDER.index(c) if c in CAT_ORDER else 99, c)


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", str(value).strip().lower()).strip("-")


def country_bucket(country_code, named):
    code = (country_code or "").strip().upper()
    return code if code in named else OTHERS


class CountryIndex:
    """Resolve the country a channel belongs to.

    Three signals, strongest first: an explicit `country_overrides` pin, a
    country named at the start or the end of the channel name (the brand states
    where it belongs), the regional feed in the channel id
    (`RTRPlaneta.ru@US`), and finally the country iptv-org registers the channel
    under. A registered country is the licence country, so a UK-licensed
    channel aimed at another market is labelled for that market when its name
    says so; the pin covers a brand that carries a country word without
    belonging to it.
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

    def __init__(self, metadata, country_overrides=None):
        self.name_to_code = {}
        self.code_to_name = {}
        self.codes = set()
        self.overrides = {
            str(tvg_id): str(code).strip().upper()
            for tvg_id, code in (country_overrides or {}).items()
        }
        for channel in metadata:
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
        override = self.overrides.get(str(channel.get("tvg_id") or ""))
        if override:
            return override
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
    """Display name: the country code bracketed in front of the channel name."""
    return f"[{countries.code(channel)}] {channel['name']}"


def channel_tvg_id(channel):
    return channel["tvg_id"]


def bucket_key(bucket, named):
    rank = named.index(bucket) if bucket in named else len(named)
    return (bucket == OTHERS, rank, bucket)


def category_catalog(known_groups=()):
    """Case-insensitive category name to its canonical spelling."""
    canonical = {}
    for name in CAT_ORDER:
        canonical.setdefault(name.casefold(), name)
    for name in known_groups or ():
        text = str(name).strip()
        if text:
            canonical.setdefault(text.casefold(), text)
    canonical.setdefault("undefined", "Undefined")
    return canonical


def resolve_category_names(raw, known_groups=()):
    """The requested categories in canonical spelling; None keeps every category."""
    if raw is None:
        return None
    if isinstance(raw, str):
        if raw.strip().lower() == ALL:
            return None
        values = [value.strip() for value in raw.split(",") if value.strip()]
    elif isinstance(raw, list):
        values = [str(value).strip() for value in raw if str(value).strip()]
    else:
        raise SystemExit(
            "country_category_lineups.categories must be a list of category "
            "names or 'all'."
        )
    canonical = category_catalog(known_groups)
    wanted = []
    unknown = []
    for value in values:
        name = canonical.get(value.casefold())
        if name is None:
            unknown.append(value)
        elif name not in wanted:
            wanted.append(name)
    if unknown:
        raise SystemExit(
            "country_category_lineups.categories has unknown categories: "
            + ", ".join(unknown)
            + ". Known categories: "
            + ", ".join(sorted(canonical.values(), key=cat_key))
        )
    return wanted


def resolve_scopes(policy, known_groups=()):
    """Resolve the country and country/category lineup scopes."""
    renamed = {
        "lineup_countries": "country_lineups",
        "lineup_category_countries": "country_category_lineups",
    }
    for old, new in renamed.items():
        if old in policy:
            raise SystemExit(
                f"playlist-policy.yml uses {old!r}, which is now {new!r}."
            )

    countries = policy.get("country_lineups")
    if countries is None:
        country_mode = list(NAMED_COUNTRIES)
    elif isinstance(countries, str) and countries.strip().lower() == ALL:
        country_mode = ALL
    elif isinstance(countries, list):
        country_mode = [str(code).strip().upper() for code in countries if str(code).strip()]
    else:
        raise SystemExit("country_lineups must be a list of codes or 'all'.")

    raw = policy.get("country_category_lineups")
    if raw is None:
        category_countries = []
        category_names = None
    elif isinstance(raw, dict):
        listed = raw.get("countries")
        if not isinstance(listed, list) or not listed:
            raise SystemExit(
                "country_category_lineups.countries must be a non-empty list "
                "of country codes."
            )
        category_countries = []
        for code in listed:
            text = str(code).strip()
            if not text:
                continue
            category_countries.append(
                OTHERS if text.upper() == OTHERS.upper() else text.upper())
        for code in category_countries:
            if code != OTHERS and not re.fullmatch(r"[A-Z]{2}", code):
                raise SystemExit(
                    f"country_category_lineups.countries has an invalid country "
                    f"code {code!r}; use a two-letter code or Others."
                )
        if "categories" not in raw:
            raise SystemExit(
                "country_category_lineups.categories is required; use 'all' "
                "to keep every category."
            )
        category_names = resolve_category_names(raw.get("categories"), known_groups)
    else:
        raise SystemExit(
            "country_category_lineups must be a mapping with `countries` and "
            "`categories`."
        )

    return country_mode, category_countries, category_names


def country_lineups(base, countries, country_mode, category_countries,
                    category_names):
    """Country lineups plus the selected country/category lineups.

    Every bucket gets a lineup, however few channels it holds; a channel whose
    country cannot be resolved still lands in ``Others``.
    """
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

    country_buckets = {bucket: list(items) for bucket, items in by_bucket.items()}

    lineups = []
    for bucket in sorted(country_buckets, key=lambda value: bucket_key(value, named)):
        items = country_buckets[bucket]
        if not items:
            continue
        lineups.append((bucket, f"playlist-{slug(bucket)}.yml", items,
                        f"country {bucket}"))

    if not category_countries or category_names == []:
        return lineups

    canonical = category_catalog(channel.get("group") for channel in base)
    wanted = (None if category_names is None
              else {name.casefold() for name in category_names})
    for bucket in sorted(set(category_countries), key=lambda value: bucket_key(value, named)):
        source = (country_buckets.get(bucket, []) if bucket == OTHERS
                  else by_bucket.get(bucket, []))
        by_combo = defaultdict(list)
        for channel in source:
            raw_group = str(channel.get("group") or "Undefined").strip() or "Undefined"
            category = canonical.get(raw_group.casefold(), raw_group)
            if wanted is not None and category.casefold() not in wanted:
                continue
            by_combo[category].append(channel)
        for category in sorted(by_combo, key=cat_key):
            lineups.append((
                f"{bucket}.{category}",
                f"playlist-{slug(bucket)}-{slug(category)}.yml",
                by_combo[category],
                f"country {bucket}, category {category}",
            ))
    return lineups


def build_lineups(base, countries, policy, known_groups=None):
    groups = (known_groups if known_groups is not None
              else {channel.get("group") for channel in base if channel.get("group")})
    country_mode, category_countries, category_names = \
        resolve_scopes(policy, groups)
    return country_lineups(base, countries, country_mode, category_countries,
                           category_names)


def natural_key(value):
    """Sort keys that compare digit runs numerically (CCTV 4 before CCTV 12)."""
    parts = re.split(r"(\d+)", value)
    return [(0, int(part)) if part.isdigit() else (1, part.casefold())
            for part in parts if part]


def channel_sort_key(channel, countries):
    return (countries.code(channel), natural_key(channel["name"]),
            channel_tvg_id(channel))


QUALITY_RANK = {
    "1080p": 9, "1080i": 8, "720p": 7, "576p": 6, "576i": 5,
    "540p": 4, "504p": 4, "480p": 3, "396p": 2, "360p": 2, "240p": 1,
}


def is_domain_url(url):
    """A hostname is preferred over a bare address for a stream."""
    host = urllib.parse.urlsplit(str(url or "")).hostname or ""
    if not host:
        return False
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return True
    return False


def stream_urls(channel):
    """Every declared stream URL of a channel, before selection."""
    rows = channel.get("streams") or []
    if rows:
        return [row.get("url") for row in rows if supported_stream(row.get("url"))]
    urls = [channel.get("url")] if supported_stream(channel.get("url")) else []
    urls += [url for url in channel.get("alt_urls") or [] if supported_stream(url)]
    return urls


FEED_QUALITY = {"UHD": 4, "4K": 4, "FHD": 3, "HD": 2, "SD": 1}


def _feed_quality(tvg_id):
    value = str(tvg_id or "")
    feed = value.split("@", 1)[1].upper() if "@" in value else ""
    return FEED_QUALITY.get(feed, 0)


def _remove_stream_url(entry, url):
    rows = entry.get("streams") or []
    if rows:
        entry["streams"] = [row for row in rows if row.get("url") != url]
        return
    alternatives = [value for value in entry.get("alt_urls") or []
                    if value != url]
    if entry.get("url") == url:
        entry["url"] = alternatives[0] if alternatives else ""
        entry["alt_urls"] = alternatives[1:]
    else:
        entry["alt_urls"] = alternatives


TVG_COUNTRY = re.compile(r"^[^.]+\.([a-z]{2})@")


def _duplicate_rank(entry):
    """Prefer the feed whose tvg_id country matches, then language, then sources."""
    match = TVG_COUNTRY.match(str(entry.get("tvg_id") or ""))
    country = str(entry.get("country_code") or "").lower()
    return (1 if match and match.group(1) == country else 0,
            len(entry.get("streams") or []),
            1 if entry.get("languages") else 0)


def dedupe_display_names(entries):
    """Keep one entry per display name inside a country.

    The catalog lists the same channel twice with an HD/SD or foreign-feed
    suffix (``AMC Latin America`` as ``@Panregional`` and ``@SD``). Dispatcharr
    would import both. Rank by: the tvg_id country matches the channel country,
    then a known language, then more sources; ties keep the first entry.
    """
    picked = {}
    keys = []
    for entry in entries:
        name = str(entry.get("name") or "").strip().casefold()
        if not name:
            key = ("", id(entry))
        else:
            key = ((entry.get("country_code") or "").upper(), name)
        if key not in picked:
            picked[key] = entry
            keys.append(key)
        elif _duplicate_rank(entry) > _duplicate_rank(picked[key]):
            picked[key] = entry
    return [picked[key] for key in keys]


def dedupe_stream_urls(entries):
    """Give each stream URL to exactly one playlist entry.

    Dispatcharr keys a stream by URL, so a URL listed under two entries is
    imported once and the other channel loses its source (or hijacks the first
    channel's backup). Prefer the owner that would otherwise have no stream,
    then the higher feed quality, and remove the URL from the others, promoting
    their next stream. Operator pins are applied later and are not deduplicated.
    """
    owners = defaultdict(list)
    for entry in entries:
        for url in dict.fromkeys(stream_urls(entry)):
            owners[url].append(entry)
    for url, group in owners.items():
        if len(group) < 2:
            continue

        def rank(entry):
            return (
                0 if len(stream_urls(entry)) == 1 else 1,
                -_feed_quality(entry.get("tvg_id")),
            )

        winner = sorted(group, key=rank)[0]
        for entry in group:
            if entry is not winner:
                _remove_stream_url(entry, url)
    return entries


def load_country_overrides(policy, metadata):
    """The operator's per-channel country labels, validated against the catalog.

    A brand can carry a country word that is not its licence country (NTD TV
    China is a US channel), so the policy may pin the ISO code per tvg_id.
    """
    raw = policy.get("country_overrides")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SystemExit("country_overrides must map a tvg_id to a two-letter code")
    known = {entry.get("tvg_id") for entry in metadata}
    codes = {str(entry.get("country_code") or "").strip().upper() for entry in metadata}
    overrides = {}
    unknown = []
    invalid = []
    for tvg_id, code in raw.items():
        channel_id = str(tvg_id or "").strip()
        value = str(code or "").strip().upper()
        if channel_id not in known:
            unknown.append(channel_id)
        if not re.fullmatch(r"[A-Z]{2}", value) or value not in codes:
            invalid.append(value)
        overrides[channel_id] = value
    if unknown:
        raise SystemExit(
            "country_overrides names tvg_ids absent from metadata.yml: "
            + ", ".join(sorted(unknown))
        )
    if invalid:
        raise SystemExit(
            "country_overrides has unknown country codes: " + ", ".join(sorted(invalid))
        )
    return overrides


def select_stream_urls(channel):
    """Order a channel's streams: an operator override first, then the catalog.

    Catalog streams sort by domain host, quality and absence of a geo label; an
    override keeps the operator's declared order, so the first one is the
    primary and the rest become fallbacks.
    """
    rows = channel.get("streams") or []
    if not rows:
        return stream_urls(channel)
    overrides = [row for row in rows if row.get("override")]
    catalog = [row for row in rows if not row.get("override")]
    ordered = overrides + sorted(
        catalog,
        key=lambda row: (
            0 if is_domain_url(row.get("url")) else 1,
            -QUALITY_RANK.get(str(row.get("quality") or "").lower(), 0),
            1 if "Geo-blocked" in (row.get("labels") or []) else 0,
        ),
    )
    return [row.get("url") for row in ordered if supported_stream(row.get("url"))]


OVERRIDE_METADATA = ("reason", "verified_at", "review_after", "expected_name",
                     "expected_group")
OVERRIDES_REPORT = "stream-overrides-report.yml"
OVERRIDES_AUDIT = "stream-overrides-audit.yml"
STREAM_HEALTH = "stream-health.yml"
DEFAULT_STREAM_HEALTH_MAX_AGE_HOURS = 168


def _override_date(value, source, channel_id, key):
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        date.fromisoformat(text)
    except ValueError:
        raise SystemExit(
            f"{source}: override {channel_id!r} has an invalid {key} date: {value!r}"
        )
    return text


def _override_channels(source, channel_id, aliases):
    cleaned = []
    for alias in aliases or []:
        text = str(alias or "").strip()
        if not text:
            raise SystemExit(
                f"{source}: override {channel_id!r} has an empty alias"
            )
        if text not in cleaned:
            cleaned.append(text)
    return cleaned


def load_stream_overrides(path):
    """The operator's per-channel stream pins, normalized for ``apply_stream_overrides``.

    ``overrides`` maps a channel identity to one URL, a list of URLs, or a
    mapping with ``streams``, an optional ``replace``, optional ``aliases`` and
    optional lifecycle metadata (``reason``, ``verified_at``, ``review_after``,
    ``expected_name``, ``expected_group``).

    The key is either an exact metadata ``tvg_id`` (``BBCAlba.uk@SD``) or a
    channel id without the feed (``BBCAlba.uk``), resolved to the catalog's main
    feed at apply time. ``aliases`` lists earlier ``tvg_id`` values so a feed
    rename keeps the pin attached.
    """
    if not path or not os.path.isfile(path):
        return {}
    payload = yaml.safe_load(open(path, encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise SystemExit(f"{path}: the top level must be a mapping")
    raw = payload.get("overrides")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise SystemExit(f"{path}: `overrides` must map a tvg_id to its streams")
    overrides = {}
    for tvg_id, value in raw.items():
        channel_id = str(tvg_id or "").strip()
        if not channel_id:
            raise SystemExit(f"{path}: every override needs a non-empty tvg_id")
        replace = False
        fallback_to_original = True
        aliases = []
        metadata = {}
        if isinstance(value, str):
            urls = [value]
        elif isinstance(value, list):
            urls = value
        elif isinstance(value, dict):
            allowed = {"streams", "replace", "fallback_to_original", "aliases",
                       *OVERRIDE_METADATA}
            unknown = set(value) - allowed
            if unknown:
                raise SystemExit(
                    f"{path}: override {channel_id!r} has unknown keys: "
                    + ", ".join(sorted(unknown))
                )
            streams = value.get("streams")
            urls = [streams] if isinstance(streams, str) else streams
            replace = bool(value.get("replace", False))
            fallback_to_original = bool(value.get("fallback_to_original", True))
            aliases = _override_channels(path, channel_id, value.get("aliases"))
            for key in OVERRIDE_METADATA:
                if key in value:
                    metadata[key] = str(value.get(key) or "").strip()
            for key in ("verified_at", "review_after"):
                if metadata.get(key):
                    metadata[key] = _override_date(
                        metadata.get(key), path, channel_id, key)
        else:
            raise SystemExit(
                f"{path}: override {channel_id!r} must be a URL, a list of URLs "
                "or a mapping with `streams`"
            )
        if not isinstance(urls, list) or not urls:
            raise SystemExit(f"{path}: override {channel_id!r} needs at least one stream")
        cleaned = []
        for url in urls:
            text = str(url or "").strip()
            if not supported_stream(text):
                raise SystemExit(
                    f"{path}: override {channel_id!r} has a non-HTTP(S) stream: {url!r}"
                )
            if text not in cleaned:
                cleaned.append(text)
        overrides[channel_id] = {
            "streams": cleaned,
            "replace": replace,
            "fallback_to_original": fallback_to_original,
            "aliases": aliases,
            **metadata,
        }
    return overrides


def load_override_audit(path):
    """Dead pinned URLs from an audit report, plus the report's timestamp.

    The audit is optional. Without it no pinned URL is treated as dead and a
    ``replace`` pin keeps its current meaning.
    """
    if not path or not os.path.isfile(path):
        return {"dead_urls": set(), "generated_at": ""}
    payload = yaml.safe_load(open(path, encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise SystemExit(f"{path}: the audit report must be a mapping")
    dead = set()
    for row in payload.get("dead_pins") or []:
        if not isinstance(row, dict):
            raise SystemExit(f"{path}: every dead_pins entry must be a mapping")
        url = str(row.get("url") or "").strip()
        if url:
            dead.add(url)
    return {
        "dead_urls": dead,
        "generated_at": str(payload.get("generated_at") or ""),
    }


def load_stream_health(path, max_age_hours=DEFAULT_STREAM_HEALTH_MAX_AGE_HOURS,
                       now=None):
    """Dead catalog URLs from a stream-health report, plus its timestamp.

    The report is a single probe snapshot, so a stale one is ignored: the daily
    refresh replays it for every run, and an old snapshot must not keep a
    recovered stream out of the playlists forever. ``stale`` tells the caller a
    fresh probe is due.
    """
    if not path or not os.path.isfile(path):
        return {"dead_urls": set(), "generated_at": "", "stale": False}
    payload = yaml.safe_load(open(path, encoding="utf-8")) or {}
    if not isinstance(payload, dict):
        raise SystemExit(f"{path}: the stream-health report must be a mapping")
    dead = set()
    for row in payload.get("dead_streams") or []:
        if not isinstance(row, dict):
            raise SystemExit(f"{path}: every dead_streams entry must be a mapping")
        url = str(row.get("url") or "").strip()
        if url:
            dead.add(url)
    generated_at = str(payload.get("generated_at") or "")
    stale = False
    if dead and max_age_hours and generated_at:
        try:
            stamp = datetime.fromisoformat(generated_at)
        except ValueError:
            stamp = None
        if stamp is not None:
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            age = (now or datetime.now(timezone.utc)) - stamp
            if age.total_seconds() > max_age_hours * 3600:
                stale = True
                dead = set()
                print(f"warning: {path} is older than {max_age_hours}h; "
                      "ignoring its dead streams", file=sys.stderr)
    return {"dead_urls": dead, "generated_at": generated_at, "stale": stale}


def _resolve_override(key, spec, by_id):
    """Resolve an override key to a catalog tvg_id and the resolution kind."""
    if key in by_id:
        return key, "exact"
    for alias in spec.get("aliases") or []:
        if alias in by_id:
            return alias, "alias"
    if "@" not in key:
        candidates = [tvg_id for tvg_id in by_id
                      if str(tvg_id or "").startswith(key + "@")]
        main_feeds = [tvg_id for tvg_id in candidates
                      if by_id[tvg_id].get("is_main_feed")]
        if len(main_feeds) == 1:
            return main_feeds[0], "main_feed"
        if len(candidates) == 1:
            return candidates[0], "only_feed"
        if candidates:
            return None, "ambiguous"
    return None, "missing"


def pinned_tvg_ids(entries, overrides):
    """Channels a resolvable operator pin will attach to.

    The dead/excluded-host filters run before the pins; without this set a
    channel whose catalog streams all failed would be removed before its pin
    could replace them, and the pin would be reported missing.
    """
    by_id = {entry.get("tvg_id"): entry for entry in entries}
    protected = set()
    for key, spec in (overrides or {}).items():
        tvg_id, _ = _resolve_override(key, spec, by_id)
        if tvg_id:
            protected.add(tvg_id)
    return protected


def apply_stream_overrides(entries, overrides, strict=True, report=None,
                           dead_urls=None):
    """Prepend the operator's stream pins, or replace the catalog streams with them.

    The runtime refresh calls this with ``strict=False``: a pin the catalog can
    no longer resolve is reported and skipped so one upstream removal cannot
    abort the whole refresh. The offline generator and the audit command use
    ``strict=True`` to catch typos and feed drift before they reach the host.

    ``dead_urls`` comes from an audit report: a dead pin is skipped, and a
    ``replace`` pin with no live URL falls back to the catalog unless the pin
    sets ``fallback_to_original: false``.
    """
    summary = report if report is not None else {}
    dead = dead_urls or set()
    summary.setdefault("pins", len(overrides or {}))
    summary.setdefault("applied", 0)
    summary.setdefault("resolved", [])
    summary.setdefault("missing", [])
    summary.setdefault("ambiguous", [])
    summary.setdefault("expired", [])
    summary.setdefault("identity_changed", [])
    summary.setdefault("dead_pins", [])
    summary.setdefault("fallback_to_original", [])
    if not overrides:
        return entries
    by_id = {entry.get("tvg_id"): entry for entry in entries}
    today = date.today().isoformat()
    for key, spec in overrides.items():
        tvg_id, how = _resolve_override(key, spec, by_id)
        if tvg_id is None:
            summary[how].append(key)
            continue
        summary["applied"] += 1
        if how != "exact":
            summary["resolved"].append(
                {"declared": key, "tvg_id": tvg_id, "via": how})
        entry = by_id[tvg_id]
        expected_name = spec.get("expected_name") or ""
        if expected_name and entry.get("name") != expected_name:
            summary["identity_changed"].append({
                "tvg_id": tvg_id,
                "expected_name": expected_name,
                "actual_name": entry.get("name") or "",
            })
            print(f"warning: {tvg_id} is named {entry.get('name')!r}, "
                  f"expected {expected_name!r}", file=sys.stderr)
        expected_group = spec.get("expected_group") or ""
        if expected_group and entry.get("group") != expected_group:
            summary["identity_changed"].append({
                "tvg_id": tvg_id,
                "expected_group": expected_group,
                "actual_group": entry.get("group") or "",
            })
            print(f"warning: {tvg_id} is in group {entry.get('group')!r}, "
                  f"expected {expected_group!r}", file=sys.stderr)
        review_after = spec.get("review_after") or ""
        if review_after and review_after <= today:
            summary["expired"].append(tvg_id)
            print(f"warning: {tvg_id} override review date {review_after} has passed",
                  file=sys.stderr)
        live = []
        for url in spec.get("streams") or []:
            if url in dead:
                summary["dead_pins"].append({"tvg_id": tvg_id, "url": url})
                continue
            live.append(url)
        pinned = [
            {"url": url, "quality": None, "labels": [], "referrer": None,
             "user_agent": None, "title": "override", "override": True}
            for url in live
        ]
        catalog = list(entry.get("streams") or [])
        if spec.get("replace", False):
            if pinned:
                entry["streams"] = pinned
            elif spec.get("fallback_to_original", True):
                entry["streams"] = catalog
                summary["fallback_to_original"].append(tvg_id)
            else:
                entry["streams"] = []
        else:
            entry["streams"] = pinned + catalog
    missing = sorted(summary["missing"])
    ambiguous = sorted(summary["ambiguous"])
    summary["missing"] = missing
    summary["ambiguous"] = ambiguous
    if missing or ambiguous:
        parts = []
        if missing:
            parts.append("absent from metadata.yml: " + ", ".join(missing))
        if ambiguous:
            parts.append("resolving to several feeds: " + ", ".join(ambiguous))
        message = "stream-overrides.yml names tvg_ids " + "; ".join(parts)
        if strict:
            raise SystemExit(message)
        print(f"warning: {message}; skipping them", file=sys.stderr)
    return entries


def fallback_urls(channel, referer_map=None):
    """Extra stream URLs for a channel, deduplicated and referer-rewritten."""
    urls = select_stream_urls(channel)
    if not urls:
        return []
    primary = rewrite_url(urls[0], referer_map)
    fallbacks = []
    for url in urls[1:]:
        rewritten = rewrite_url(url, referer_map)
        if rewritten == primary or rewritten in fallbacks:
            continue
        fallbacks.append(rewritten)
    return fallbacks


def write_override_report(out_dir, report):
    """Write the override report in the provider directory.

    Removes a stale report when the provider has no pins. A ``replace`` pin that
    applies without live URLs is listed under ``fallback_to_original``.
    """
    path = os.path.join(out_dir, OVERRIDES_REPORT)
    if not report or not report.get("pins"):
        if os.path.isfile(path):
            os.remove(path)
        return ""
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **report,
    }
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(GENERATED_MARKER + "\n")
        yaml.safe_dump(payload, handle, allow_unicode=True, sort_keys=True,
                       default_flow_style=False)
    return path


def load_epg_exclude_sites(policy, source="playlist-policy.yml"):
    """EPG site slugs the operator excludes because the running image lacks them."""
    raw = (policy or {}).get("epg_exclude_sites") or []
    if not isinstance(raw, list):
        raise SystemExit(f"{source}: epg_exclude_sites must be a list of site names")
    sites = []
    for entry in raw:
        site = str(entry or "").strip().lower().rstrip(".")
        if not re.fullmatch(r"[a-z0-9.-]+", site) or ".." in site:
            raise SystemExit(f"{source}: invalid epg_exclude_sites entry {entry!r}")
        sites.append(site)
    return sites


def write_playlist(path, items, header, countries, numbered=False, referer_map=None):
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
        lines.append(f"    url: {json.dumps(rewrite_url((select_stream_urls(c) or [c.get('url')])[0], referer_map), ensure_ascii=False)}")
        fallbacks = fallback_urls(c, referer_map)
        if fallbacks:
            lines.append("    alt_urls:")
            for fallback in fallbacks:
                lines.append(f"      - {json.dumps(fallback, ensure_ascii=False)}")
    open(path, "w").write("\n".join(lines) + "\n")


def load_language_overrides(policy):
    """The operator's tvg_id -> ISO 639-2 audio language pins."""
    raw = (policy or {}).get("language_overrides") or {}
    if not isinstance(raw, dict):
        raise SystemExit("language_overrides must map a tvg_id to an ISO 639 code")
    overrides = {}
    for tvg_id, code in raw.items():
        value = str(code or "").strip().lower()
        if not re.fullmatch(r"[a-z]{2,3}", value):
            raise SystemExit(
                f"language_overrides value {code!r} for {tvg_id} is not an ISO 639 code")
        overrides[str(tvg_id).strip()] = value
    return overrides


def write_languages(out_dir, entries, overrides=None):
    """Write tvg_id -> ISO 639-2 audio language for the stream resolver."""
    languages = {}
    for entry in entries or ():
        tvg_id = entry.get("tvg_id")
        if not tvg_id:
            continue
        code = (overrides or {}).get(tvg_id) or (
            entry["languages"][0] if entry.get("languages") else "")
        if code:
            languages[tvg_id] = code
    with open(os.path.join(out_dir, LANGUAGES), "w", encoding="utf-8") as handle:
        handle.write(GENERATED_MARKER + "\n")
        handle.write("# tvg_id to the channel's first ISO 639-2 audio language; the\n"
                     "# stream resolver selects the matching audio rendition.\n")
        yaml.safe_dump(languages, handle, allow_unicode=True, sort_keys=True,
                       default_flow_style=False)


def prune_generated(out_dir, playlist_dir, keep):
    """Remove generated playlist files that are not part of this run."""
    legacy_dirs = [os.path.join(out_dir, name) for name in LEGACY_PLAYLIST_DIRS]
    for directory in [out_dir, playlist_dir, *legacy_dirs]:
        if not os.path.isdir(directory):
            continue
        kept = keep if os.path.abspath(directory) == os.path.abspath(playlist_dir) else set()
        for name in sorted(os.listdir(directory)):
            if not (name.endswith(".yml") and name.startswith("playlist-")):
                continue
            if name in kept:
                continue
            path = os.path.join(directory, name)
            if not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as handle:
                    first = handle.readline().rstrip("\n")
            except OSError:
                continue
            if first == GENERATED_MARKER:
                os.remove(path)
    for directory in legacy_dirs:
        if os.path.isdir(directory) and not os.listdir(directory):
            os.rmdir(directory)


def supported_stream(url):
    """Dispatcharr imports HTTP(S) streams; other schemes cannot become channels."""
    return str(url or "").strip().lower().startswith(("http://", "https://"))


def excluded_stream_hosts(policy, source="playlist-policy.yml",
                          key="exclude_stream_hosts"):
    """Host suffixes from a policy list (``exclude_stream_hosts`` and friends)."""
    raw = (policy or {}).get(key) or []
    if not isinstance(raw, list):
        raise SystemExit(f"{source}: {key} must be a list of host names")
    hosts = []
    for entry in raw:
        host = str(entry or "").strip().lower().strip(".")
        if not re.fullmatch(r"[a-z0-9.-]+", host) or ".." in host:
            raise SystemExit(f"{source}: invalid {key} entry {entry!r}")
        hosts.append(host)
    return hosts


def stream_host(url):
    """Lower-cased host of a stream URL ('' when it has none)."""
    return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()


def host_excluded(host, suffixes):
    """True when the host is one of the suffixes or a subdomain of one."""
    return any(host == suffix or host.endswith("." + suffix) for suffix in suffixes)


def drop_excluded_streams(entries, hosts, protected=None):
    """Drop the streams on an excluded host; a channel left with none is dropped.

    ``protected`` is the set of tvg_ids a resolvable operator pin will attach to;
    those entries are kept even when every catalog stream is filtered, so the pin
    can replace them instead of being reported missing.
    """
    if not hosts:
        return list(entries)
    protected = set(protected or ())
    kept = []
    for entry in entries:
        rows = entry.get("streams") or []
        if rows:
            remaining = [
                row for row in rows
                if not host_excluded(stream_host(row.get("url")), hosts)
            ]
            if not remaining and entry.get("tvg_id") not in protected:
                continue
            kept.append(dict(entry, streams=remaining))
            continue
        entry = dict(entry)
        if host_excluded(stream_host(entry.get("url")), hosts):
            entry["url"] = ""
        entry["alt_urls"] = [
            url for url in entry.get("alt_urls") or []
            if not host_excluded(stream_host(url), hosts)
        ]
        if stream_urls(entry) or entry.get("tvg_id") in protected:
            kept.append(entry)
    return kept


def drop_dead_streams(entries, urls, protected=None):
    """Drop the catalog URLs a stream audit found dead; an empty channel goes.

    The filter matches the URL exactly, so a channel keeps its other sources and
    only leaves the playlists when nothing is left. ``protected`` entries stay
    for a resolvable operator pin; the pin's own dead-URL handling runs later.
    """
    dead = set(urls or ())
    if not dead:
        return list(entries)
    protected = set(protected or ())
    kept = []
    for entry in entries:
        rows = entry.get("streams") or []
        if rows:
            remaining = [row for row in rows if row.get("url") not in dead]
            if not remaining and entry.get("tvg_id") not in protected:
                continue
            kept.append(dict(entry, streams=remaining))
            continue
        entry = dict(entry)
        if entry.get("url") in dead:
            entry["url"] = ""
        entry["alt_urls"] = [url for url in entry.get("alt_urls") or []
                             if url not in dead]
        if stream_urls(entry) or entry.get("tvg_id") in protected:
            kept.append(entry)
    return kept


def load_dead_hosts(path):
    """Hosts confirmed dead by ``scripts/audit_iptv_hosts.py`` (comments allowed)."""
    if not path or not os.path.isfile(path):
        return []
    hosts = []
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            host = raw.split("#", 1)[0].strip().lower().strip(".")
            if host:
                hosts.append(host)
    return hosts


def load_referer_map(path):
    """The operator-managed Referer proxy map; empty when the file is absent."""
    if not path or not os.path.isfile(path):
        return {"proxy_base": "", "mappings": []}
    payload = yaml.safe_load(open(path, encoding="utf-8")) or {}
    proxy_base = str(payload.get("proxy_base") or "").strip().rstrip("/")
    mappings = []
    seen = set()
    for entry in payload.get("mappings") or []:
        if not isinstance(entry, dict):
            raise SystemExit(f"{path}: every mapping must be a mapping")
        identifier = str(entry.get("id") or "").strip()
        scheme = str(entry.get("scheme") or "").strip().lower()
        host = str(entry.get("host") or "").strip()
        referer = str(entry.get("referer") or "").strip()
        user_agent = str(entry.get("user_agent") or "").strip()
        cookie = str(entry.get("cookie") or "").strip()
        cf = bool(entry.get("cf", False))
        sni = entry.get("sni", True) is not False
        proxy = bool(entry.get("proxy", False))
        prefix_path = str(entry.get("path") or "").strip()
        if not re.fullmatch(r"[a-z0-9-]+", identifier):
            raise SystemExit(f"{path}: invalid mapping id {identifier!r}")
        if identifier in seen:
            raise SystemExit(f"{path}: duplicate mapping id {identifier!r}")
        if scheme not in ("http", "https") or not host:
            raise SystemExit(f"{path}: mapping {identifier!r} needs scheme and host")
        if not (referer or user_agent or cookie or cf):
            raise SystemExit(f"{path}: mapping {identifier!r} needs a referer, user_agent, cookie or cf")
        if prefix_path and not prefix_path.startswith("/"):
            raise SystemExit(f"{path}: mapping {identifier!r} path must start with '/'")
        if prefix_path and not prefix_path.endswith("/"):
            prefix_path += "/"
        seen.add(identifier)
        mappings.append({
            "id": identifier,
            "scheme": scheme,
            "host": host,
            "path": prefix_path,
            "referer": referer,
            "user_agent": user_agent,
            "cookie": cookie,
            "cf": cf,
            "sni": sni,
            "proxy": proxy,
            "prefix": f"{scheme}://{host}{prefix_path}",
        })
    mappings.sort(key=lambda item: len(item["prefix"]), reverse=True)
    return {"proxy_base": proxy_base, "mappings": mappings}


def rewrite_url(url, referer_map):
    """Point a mapped upstream URL at the referer proxy; longest prefix wins."""
    proxy_base = (referer_map or {}).get("proxy_base")
    if not proxy_base:
        return url
    match = None
    for entry in referer_map.get("mappings") or []:
        if url.startswith(entry["prefix"]):
            if match is None or len(entry["prefix"]) > len(match["prefix"]):
                match = entry
    if match is None:
        return url
    rest = url[len(match["prefix"]):].lstrip("/")
    return f"{proxy_base}/{match['id']}/{rest}" if rest else f"{proxy_base}/{match['id']}/"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--epg-out", required=True)
    parser.add_argument("--referer-map", help="operator-managed Referer proxy map; defaults to no rewrite")
    parser.add_argument("--dead-hosts", help="hosts confirmed dead by audit_iptv_hosts.py")
    parser.add_argument("--stream-overrides",
                        help="operator stream pins; defaults to no overrides")
    parser.add_argument("--overrides-audit",
                        help="audit report whose dead pins are skipped and reported")
    parser.add_argument("--stream-health",
                        help="stream audit report whose dead catalog URLs are skipped")
    parser.add_argument(
        "--stream-overrides-strict",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="fail when a pin cannot be resolved against metadata (default); "
             "the host refresh always runs tolerant",
    )
    args = parser.parse_args()

    if os.path.abspath(args.out_dir) == os.path.dirname(os.path.abspath(args.policy)):
        raise SystemExit(
            f"--out-dir {args.out_dir} is the operator config directory that holds "
            f"{args.policy}; generated playlists belong under .cache/iptv/<host>/<provider>")

    metadata = yaml.safe_load(open(args.metadata)) or []
    policy = yaml.safe_load(open(args.policy)) or {}
    excluded = set(policy.get("exclude_categories") or EXCLUDED_CATEGORIES)
    policy_hosts = excluded_stream_hosts(policy, args.policy)
    drop_hosts = policy_hosts + load_dead_hosts(getattr(args, "dead_hosts", None))
    overrides = load_stream_overrides(getattr(args, "stream_overrides", None))
    protected = pinned_tvg_ids(metadata, overrides)
    metadata = drop_excluded_streams(metadata, drop_hosts, protected)
    stream_health = load_stream_health(getattr(args, "stream_health", None))
    metadata = drop_dead_streams(metadata, stream_health["dead_urls"], protected)
    metadata = dedupe_stream_urls(metadata)
    audit = load_override_audit(getattr(args, "overrides_audit", None))
    override_report = {}
    metadata = apply_stream_overrides(
        metadata, overrides,
        strict=args.stream_overrides_strict,
        report=override_report,
        dead_urls=audit["dead_urls"])
    override_report["audit_generated_at"] = audit["generated_at"]
    override_report_path = (
        write_override_report(args.out_dir, override_report)
        if args.stream_overrides else "")
    before_dedupe = len(metadata)
    metadata = dedupe_display_names(metadata)
    duplicates_dropped = before_dedupe - len(metadata)

    epg_exclude_sites = load_epg_exclude_sites(policy, args.policy)
    country_overrides = load_country_overrides(policy, metadata)
    countries = CountryIndex(metadata, country_overrides)
    base = [c for c in metadata
            if c.get("group") not in excluded and stream_urls(c)]
    unsupported = sum(1 for c in metadata
                      if c.get("group") not in excluded and not stream_urls(c))
    referer_map = load_referer_map(args.referer_map)
    proxy_map_path = os.path.join(args.out_dir, "referer-proxy.json")
    if referer_map.get("mappings"):
        json.dump(
            {"proxy_base": referer_map["proxy_base"],
             "mappings": [
                 {key: entry[key] for key in ("id", "prefix", "scheme", "host", "path",
                                              "referer", "user_agent", "cookie", "cf")}
                 for entry in referer_map["mappings"]
             ]},
            open(proxy_map_path, "w", encoding="utf-8"),
            ensure_ascii=False,
            indent=1,
        )
    elif os.path.isfile(proxy_map_path):
        os.remove(proxy_map_path)
    known_groups = {c.get("group") for c in metadata if c.get("group")}
    lineups = build_lineups(base, countries, policy, known_groups)
    playlist_dir = os.path.join(args.out_dir, PLAYLIST_DIR)
    os.makedirs(playlist_dir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.epg_out)), exist_ok=True)

    header = [
        GENERATED_MARKER,
        "# One entry per channel; `url` is the selected upstream stream.",
    ]
    written = {BASE_PLAYLIST}
    write_playlist(os.path.join(playlist_dir, BASE_PLAYLIST), base, header,
                   countries, numbered=True, referer_map=referer_map)
    for profile, filename, items, scope in lineups:
        write_playlist(
            os.path.join(playlist_dir, filename),
            items,
            header + [f"# Lineup {profile}: {scope}."],
            countries,
            referer_map=referer_map,
        )
        written.add(filename)

    write_languages(args.out_dir, base,
                    load_language_overrides(policy))

    lineup_map = {profile: f"{PLAYLIST_DIR}/{filename}"
                  for profile, filename, _, _ in lineups}
    open(os.path.join(args.out_dir, MANIFEST), "w").write(
        GENERATED_MARKER + "\n"
        "# Lineup key to playlist file; the deploy prefixes each key with the provider\n"
        "# name and creates one profile per entry.\n"
        + yaml.safe_dump({"lineups": lineup_map}, allow_unicode=True, sort_keys=True,
                         default_flow_style=False)
    )

    epg = []
    for c in base:
        if not c.get("epg"):
            continue
        if str(c["epg"].get("site") or "").strip().lower() in epg_exclude_sites:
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
    epg_header = ("# EPG grab list for the base playlist. Generated from metadata.yml and\n"
                  "# playlist-policy.yml; only channels with an iptv-org/epg site are listed.\n")
    open(args.epg_out, "w").write(
        epg_header + yaml.safe_dump(epg, allow_unicode=True, sort_keys=False,
                                    default_flow_style=False))

    prune_generated(args.out_dir, playlist_dir, written)

    summary = {
        "metadata": len(metadata),
        "base": len(base),
        "duplicates_dropped": duplicates_dropped,
        "excluded": sorted(excluded),
        "excluded_stream_hosts": policy_hosts,
        "dead_stream_hosts": drop_hosts[len(policy_hosts):],
        "stream_health": {
            "generated_at": stream_health["generated_at"],
            "dead_streams": len(stream_health["dead_urls"]),
            "stale": stream_health["stale"],
        },
        "stream_overrides": override_report,
        "stream_overrides_report": override_report_path,
        "unsupported_streams": unsupported,
        "referer_mappings": len(referer_map.get("mappings") or []),
        "lineup_channels": len(base),
        "lineups": len(lineups),
        "epg_channels": len(epg),
        "epg_excluded_sites": epg_exclude_sites,
        "no_guide_channels": sum(1 for c in base if not c.get("epg")),
    }

    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
