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
FEED_QUALITY = {"SD", "HD", "FHD", "UHD", "4K", "HEVC", "H264", "H265"}
FEED_CODES = {"GB": "UK"}


def feed_country(tvg_id: str) -> str:
    value = str(tvg_id or "")
    if "@" not in value:
        return ""
    feed = value.split("@", 1)[1].strip()
    if not feed or feed.upper() in FEED_QUALITY:
        return ""
    if len(feed) == 2 and feed.isalpha():
        return FEED_CODES.get(feed.upper(), feed.upper())
    return FEED_NAMES.get(feed.upper(), "")


def country(tvg_id: str, name: str) -> str:
    feed = feed_country(tvg_id)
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
