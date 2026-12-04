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


def country(tvg_id: str, name: str) -> str:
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
