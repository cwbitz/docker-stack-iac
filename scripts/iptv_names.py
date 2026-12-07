"""Channel-name normalization shared by the name and source-order scripts.

Kept free of third-party imports so it also runs on the managed host with the
system Python.
"""
from __future__ import annotations

import re

PREFIX = re.compile(r"^\[[A-Za-z]{2}\]\s*")
QUALITY = re.compile(r"\s*\(\d+[pi]\)\s*$")
GEO = re.compile(r"\s*\[Geo-blocked\]\s*$", re.I)
NOT24 = re.compile(r"\s*[\[(]Not 24/7[\])]\s*$", re.I)
COUNTRY = re.compile(r"\.([A-Za-z]{2})(?:@|$)")
DIGITS = re.compile(r"(\d+)")

# The tvg-id feed is a broadcast area; when it names a country, that country is
# what the channel is for (``ThePetCollective.us@Australia`` -> AU).
FEED_NAMES = {
    "AUSTRALIA": "AU", "BRAZIL": "BR", "CANADA": "CA",
    "UNITED KINGDOM": "UK", "UNITED STATES": "US", "GERMANY": "DE",
    "FRANCE": "FR", "ITALY": "IT", "SPAIN": "ES", "MEXICO": "MX",
    "INDIA": "IN", "TURKEY": "TR", "RUSSIA": "RU", "POLAND": "PL",
    "NETHERLANDS": "NL", "PORTUGAL": "PT", "SWEDEN": "SE", "NORWAY": "NO",
    "DENMARK": "DK", "FINLAND": "FI", "IRELAND": "IE", "SINGAPORE": "SG",
    "NEW ZEALAND": "NZ", "SOUTH AFRICA": "ZA", "ARGENTINA": "AR",
    "CHILE": "CL", "COLOMBIA": "CO", "PERU": "PE", "VENEZUELA": "VE",
    "JAPAN": "JP", "KOREA": "KR", "CHINA": "CN", "TAIWAN": "TW",
    "HONG KONG": "HK", "PHILIPPINES": "PH", "INDONESIA": "ID",
    "MALAYSIA": "MY", "THAILAND": "TH", "VIETNAM": "VN", "PAKISTAN": "PK",
    "BANGLADESH": "BD", "SAUDI ARABIA": "SA", "UAE": "AE", "ISRAEL": "IL",
    "GREECE": "GR", "CZECH REPUBLIC": "CZ", "ROMANIA": "RO",
    "HUNGARY": "HU", "BULGARIA": "BG", "CROATIA": "HR", "SERBIA": "RS",
    "SLOVAKIA": "SK", "SLOVENIA": "SI", "UKRAINE": "UA", "BELARUS": "BY",
    "KAZAKHSTAN": "KZ", "EGYPT": "EG", "MOROCCO": "MA", "NIGERIA": "NG",
    "KENYA": "KE", "ETHIOPIA": "ET", "GHANA": "GH", "ALGERIA": "DZ",
    "TUNISIA": "TN", "LEBANON": "LB", "JORDAN": "JO", "IRAQ": "IQ",
    "IRAN": "IR", "SYRIA": "SY", "QATAR": "QA", "KUWAIT": "KW",
    "BAHRAIN": "BH", "OMAN": "OM", "YEMEN": "YE", "AFGHANISTAN": "AF",
    "SRI LANKA": "LK", "NEPAL": "NP", "MYANMAR": "MM", "CAMBODIA": "KH",
    "LAOS": "LA", "MONGOLIA": "MN", "GEORGIA": "GE", "ARMENIA": "AM",
    "AZERBAIJAN": "AZ", "UZBEKISTAN": "UZ", "KYRGYZSTAN": "KG",
    "TAJIKISTAN": "TJ", "TURKMENISTAN": "TM", "MOLDOVA": "MD",
    "ALBANIA": "AL", "NORTH MACEDONIA": "MK", "MONTENEGRO": "ME",
    "BOSNIA": "BA", "KOSOVO": "XK", "ICELAND": "IS", "LUXEMBOURG": "LU",
    "MALTA": "MT", "CYPRUS": "CY", "LATVIA": "LV", "LITHUANIA": "LT",
    "ESTONIA": "EE", "COSTA RICA": "CR", "PANAMA": "PA",
    "GUATEMALA": "GT", "HONDURAS": "HN", "EL SALVADOR": "SV",
    "NICARAGUA": "NI", "DOMINICAN REPUBLIC": "DO", "PUERTO RICO": "PR",
    "CUBA": "CU", "JAMAICA": "JM", "TRINIDAD": "TT", "ECUADOR": "EC",
    "BOLIVIA": "BO", "PARAGUAY": "PY", "URUGUAY": "UY",
}
# Other country spellings iptv-org uses as feed ids and titles: endonyms, its
# own spellings (``Bulgary``, ``Pamana``) and Northern Ireland.
FEED_ALIASES = {
    "AUSTRIA": "AT", "BULGARY": "BG", "CZECHIA": "CZ", "MAGYAR": "HU",
    "NEDERLAND": "NL", "NORTHERN IRELAND": "UK", "PAMANA": "PA",
    "POLSKA": "PL", "SCHWEIZ": "CH", "SWITZERLAND": "CH", "TURKIYE": "TR",
    "USA": "US",
}
FEED_QUALITY = {"SD", "HD", "FHD", "UHD", "4K", "HEVC", "H264", "H265"}
FEED_CODES = {"GB": "UK"}
QUALITY_PREFIX = re.compile(r"^(?:4K|UHD|FHD|HD)")
QUALITY_SUFFIX = re.compile(r"(?:HD|FHD|SD|UHD|4K|HDR|HEVC|H264|H265)$")
CODE_TAIL = re.compile(r"\b([A-Z]{2})$")

# Feeds that name a domestic region of the channel's own country, so
# ``ABCTV.au@SA`` is South Australia rather than Saudi Arabia.
REGION_CODES = {"AU": {"ACT", "NSW", "NT", "QLD", "SA", "TAS", "VIC", "WA"}}

COUNTRIES = {**FEED_NAMES, **FEED_ALIASES}


def country_key(value: str) -> str:
    """A country name or feed id without spacing or punctuation."""
    return re.sub(r"[^A-Za-z]", "", value).upper()


NAME_INDEX = {country_key(name): code for name, code in COUNTRIES.items()}
NAME_COUNTRY = re.compile(
    r"\b(" + "|".join(sorted((r"\s*".join(re.escape(word) for word in name.split())
                              for name in COUNTRIES),
                             key=len, reverse=True)) + r")\b",
    re.I,
)
COUNTRY_CODES = set(COUNTRIES.values()) | set(FEED_CODES) | set(FEED_CODES.values())


def name_countries(name: str) -> set[str]:
    """Every country the title names, including parenthetical codes.

    A title that names more than one country is ambiguous (``AXN Black (United
    States) Hungary``), so the caller ignores it and falls through to the feed.
    """
    title = base_name(name)
    codes = {NAME_INDEX[country_key(match.group(1))]
             for match in NAME_COUNTRY.finditer(title)}
    for match in re.finditer(r"\(([A-Za-z]{2})\)", title):
        code = match.group(1).upper()
        if code in COUNTRY_CODES:
            codes.add(FEED_CODES.get(code, code))
    return codes


def name_country(name: str) -> str:
    """The country a channel title names, when it names exactly one.

    The title is what the viewer reads, so a single title country wins over the
    tvg-id feed and suffix (``Pluto TV Cult Films (Germany)`` with a ``.de@GB``
    id is a German channel). A title without a country, or with more than one,
    falls through to the feed.
    """
    codes = name_countries(name)
    return next(iter(codes)) if len(codes) == 1 else ""


def feed_token(feed: str) -> str:
    """A feed id without its quality tag (``ArgentinaHD`` -> ``ARGENTINA``)."""
    token = re.sub(r"[^A-Za-z0-9]", "", feed).upper()
    if token in FEED_QUALITY:
        return ""
    while True:
        trimmed = QUALITY_SUFFIX.sub("", QUALITY_PREFIX.sub("", token))
        if trimmed == token:
            return token
        token = trimmed


def feed_country(tvg_id: str) -> str:
    """The country a feed id names, when it really names one."""
    value = str(tvg_id or "")
    if "@" not in value:
        return ""
    token = feed_token(value.split("@", 1)[1].strip())
    if not token:
        return ""
    suffix = COUNTRY.search(value)
    if suffix and token in REGION_CODES.get(suffix.group(1).upper(), ()):
        return ""
    if len(token) == 2 and token.isalpha():
        return FEED_CODES.get(token, token) if token in COUNTRY_CODES else ""
    return NAME_INDEX.get(token, "")


def title_code(name: str) -> str:
    """The trailing country code a feed id confirms (``FUEL TV AU``)."""
    match = CODE_TAIL.search(base_name(name))
    if not match:
        return ""
    code = match.group(1)
    return FEED_CODES.get(code, code) if code in COUNTRY_CODES else ""


def country(tvg_id: str, name: str) -> str:
    """The country a channel is for: a single title country, then the feed.

    A country the title names wins over the feed (``Pluto TV Cult Films
    (Germany)`` with a ``.de@GB`` id is German); a title code that repeats the
    feed counts as a title country, and the id suffix is the fallback.
    """
    feed = feed_country(tvg_id)
    codes = name_countries(name)
    code = title_code(name)
    if code and code == feed:
        codes.add(code)
    if len(codes) == 1:
        return next(iter(codes))
    if feed:
        return feed
    match = COUNTRY.search(str(tvg_id or ""))
    if match:
        return match.group(1).upper()
    prefix = re.match(r"^\[([A-Za-z]{2})\]", name or "")
    return prefix.group(1).upper() if prefix else ""


def base_name(name: str) -> str:
    value = PREFIX.sub("", name or "")
    while True:
        trimmed = value
        for pattern in (QUALITY, GEO, NOT24):
            trimmed = pattern.sub("", trimmed).strip()
        if trimmed == value:
            return value.strip()
        value = trimmed


def display_name(tvg_id: str, name: str, template: str = "[{cc}] {name}") -> str:
    cc = country(tvg_id, name)
    normalized = base_name(name)
    return template.format(cc=cc, name=normalized) if cc else normalized


def natural_key(value: str) -> tuple:
    """Sort ``CCTV-7`` before ``CCTV-10`` instead of after it."""
    parts = []
    for part in DIGITS.split(value or ""):
        if not part:
            continue
        parts.append((0, int(part)) if part.isdigit() else (1, part.casefold()))
    return tuple(parts)
