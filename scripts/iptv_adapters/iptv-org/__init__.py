"""iptv-org-compatible API adapter: write channels/streams/feeds as metadata."""
from __future__ import annotations

import yaml

from . import fetch_iptv_metadata as iptv


def run(provider: dict, metadata: dict, out_path: str,
        sources_path: str, epg_sites: str) -> int:
    configured_sites = metadata.get("epg_sites")
    if isinstance(configured_sites, str):
        allowed_sites = {site.strip() for site in configured_sites.split(",")
                         if site.strip()}
    elif isinstance(configured_sites, list):
        allowed_sites = {str(site).strip() for site in configured_sites
                         if str(site).strip()}
    elif configured_sites is not None:
        raise SystemExit(
            f"provider {provider.get('name')}: metadata.epg_sites must be a list or comma string")
    else:
        allowed_sites = {site.strip() for site in str(epg_sites or "").split(",")
                         if site.strip()}
    api_base = str(metadata.get("api_base") or iptv.DEFAULT_API).strip()
    entries = iptv.build(iptv.load_api(api_base),
                         set(iptv.DEFAULT_EXCLUDED.split(",")), allowed_sites)
    with open(out_path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(entries, handle, allow_unicode=True, sort_keys=False,
                       default_flow_style=False, width=4096)
    print(f"{provider.get('name')}: {len(entries)} entries from {api_base}")
    return 0
