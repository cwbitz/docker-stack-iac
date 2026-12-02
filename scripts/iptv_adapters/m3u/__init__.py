"""M3U/M3U8 adapter: normalise a playlist into the metadata.yml schema."""
from __future__ import annotations

import json
import os
import re

from . import import_m3u_metadata as m3u

NAME_SOURCES = ("auto", "display", "tvg-name")


def resolve_m3u(location: str, sources_path: str) -> str:
    if re.match(r"^https?://", location, re.I) or os.path.isabs(location):
        return location
    return os.path.join(os.path.dirname(os.path.abspath(sources_path)), location)


def converter_argv(provider: dict, m3u_path: str, out_path: str) -> list[str]:
    metadata = provider.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise SystemExit(f"provider {provider.get('name')}: metadata must be a mapping")
    name_source = str(metadata.get("name_source") or "auto").strip()
    if name_source not in NAME_SOURCES:
        raise SystemExit(
            f"provider {provider.get('name')}: metadata.name_source must be one of "
            f"{', '.join(NAME_SOURCES)} (got {name_source!r})")
    argv = [
        "--m3u", m3u_path,
        "--out", out_path,
        "--country-code", str(metadata.get("country_code") or ""),
        "--country", str(metadata.get("country") or ""),
        "--language", str(metadata.get("language") or ""),
        "--group", str(metadata.get("group") or "General"),
        "--name-source", name_source,
        "--tvg-id-prefix", str(metadata.get("tvg_id_prefix") or ""),
    ]
    if metadata.get("include_non_http"):
        argv.append("--include-non-http")
    if metadata.get("group_map"):
        argv += ["--group-map-json",
                 json.dumps(metadata["group_map"], ensure_ascii=False)]
    epg = metadata.get("epg")
    if epg:
        if not isinstance(epg, dict):
            raise SystemExit(f"provider {provider.get('name')}: metadata.epg must be a mapping")
        argv += [
            "--epg-site", str(epg.get("site") or ""),
            "--epg-lang", str(epg.get("lang") or "en"),
            "--epg-site-id-template", str(epg.get("site_id") or "{tvg_id}"),
        ]
    if metadata.get("epg_map"):
        argv += ["--epg-map-json",
                 json.dumps(metadata["epg_map"], ensure_ascii=False)]
    return argv


def run(provider: dict, metadata: dict, out_path: str,
        sources_path: str, epg_sites: str) -> int:
    location = resolve_m3u(str(provider["m3u"]), sources_path)
    return m3u.main(converter_argv(provider, location, out_path))
