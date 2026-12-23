"""Normalize backup-stream sources into ``tvg-id`` groups.

Two source shapes are supported:

* an iptv-org API ``streams.json`` list, grouped by ``channel`` + ``feed``;
* an M3U playlist whose entries match a channel by ``tvg-id`` or, when the
  playlist has no id, by the normalized display name.

The caller supplies the known ``tvg-id`` set and a normalized-name index built
from the Dispatcharr channels, so a source can only add streams to an existing
channel. A source without a usable mapping contributes nothing.
"""
from __future__ import annotations

import json
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.request

from iptv_names import base_name

ATTR = re.compile(r'([A-Za-z0-9_-]+)=("[^"]*"|[^,\s]*)')
QUALITY = re.compile(r"\((\d+[pi])\)")
NAME_STRIP = re.compile(r"[\[\]\(\)\s_\-.,/]+")


def read_source(source: str, attempts: int = 3, timeout: float = 60) -> str:
    if source.startswith(("http://", "https://")):
        request = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0"})
        for attempt in range(1, attempts + 1):
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return response.read().decode("utf-8", "replace")
            except urllib.error.HTTPError:
                raise
            except urllib.error.URLError as error:
                if attempt == attempts:
                    raise
                print(f"{source}: {error.reason}; retrying ({attempt}/{attempts})",
                      file=sys.stderr)
                time.sleep(2 * attempt)
    with open(source, encoding="utf-8") as handle:
        return handle.read()


def source_urls(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, (list, tuple)):
        raise ValueError("backup_streams must be a URL or a list of URLs")
    return [str(item).strip() for item in value if str(item).strip()]


def normalize_name(value: str) -> str:
    text = base_name(value or "").casefold().replace("＋", "+")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    return NAME_STRIP.sub("", text)


def attrs(line: str) -> dict[str, str]:
    return {key.lower(): value.strip('"') for key, value in ATTR.findall(line)}


def m3u_entries(text: str):
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#EXTINF"):
            parsed = attrs(line)
            name = line.rsplit(",", 1)[-1].strip()
            current = {
                "tvg_id": parsed.get("tvg-id", ""),
                "name": name,
                "title": base_name(name),
                "quality": (QUALITY.search(name).group(1)
                            if QUALITY.search(name) else ""),
                "referrer": parsed.get("http-referrer", ""),
                "user_agent": parsed.get("http-user-agent", ""),
            }
        elif line.startswith("#EXTVLCOPT") and current is not None:
            option = line.split(":", 1)[1] if ":" in line else ""
            for prefix, key in (("http-referrer=", "referrer"),
                                ("http-user-agent=", "user_agent")):
                if option.startswith(prefix):
                    current[key] = option[len(prefix):].strip()
        elif line and not line.startswith("#") and current is not None:
            current["url"] = line
            yield current
            current = None


def json_groups(text: str, known: set[str]) -> dict[str, list[dict]]:
    payload = json.loads(text)
    if not isinstance(payload, list):
        raise ValueError("the API source is not a JSON list of streams")
    groups: dict[str, list[dict]] = {}
    for row in payload:
        if not isinstance(row, dict):
            continue
        channel = str(row.get("channel") or "").strip()
        url = str(row.get("url") or "").strip()
        if (not channel or not url.startswith(("http://", "https://"))
                or any(char.isspace() for char in url)):
            continue
        feed = str(row.get("feed") or "").strip()
        tvg_id = f"{channel}@{feed}" if feed else channel
        if tvg_id in known:
            groups.setdefault(tvg_id, []).append(row)
    return groups


def m3u_groups(text: str, known: set[str],
               name_index: dict[str, list[str]]) -> dict[str, list[dict]]:
    groups: dict[str, list[dict]] = {}
    for row in m3u_entries(text):
        url = str(row.get("url") or "").strip()
        if (not url.startswith(("http://", "https://"))
                or any(char.isspace() for char in url)):
            continue
        if row["tvg_id"] in known:
            targets = [row["tvg_id"]]
        else:
            targets = name_index.get(normalize_name(row["name"]), [])
        for tvg_id in targets:
            groups.setdefault(tvg_id, []).append(row)
    return groups


def load_source(source: str, known: set[str],
                name_index: dict[str, list[str]]) -> dict[str, list[dict]]:
    text = read_source(source)
    if text.lstrip().startswith("["):
        return json_groups(text, known)
    return m3u_groups(text, known, name_index)
