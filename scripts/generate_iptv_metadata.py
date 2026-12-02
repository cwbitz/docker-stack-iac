#!/usr/bin/env python3
"""Generate one provider's metadata.yml from its sources.yml entry.

Usage: generate_iptv_metadata.py --sources sources.yml --provider NAME
                                 --out metadata.yml [--if-missing]

`metadata.adapter` selects the source adapter:
- ``iptv-org`` (default when no ``m3u``): the iptv-org-compatible JSON API;
- ``m3u`` (default when ``m3u`` is set): ``import_m3u_metadata.py``.

The metadata.yml schema is the internal contract; each adapter in
``scripts/iptv_adapters/`` translates one external source into that schema.
``metadata.api_base`` is an iptv-org-adapter parameter (a mirror/fork with the
same JSON files), not a generic cross-project switch. ``--if-missing`` skips an
iptv-org fetch when the output exists; a converted M3U is always regenerated.
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys
import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
iptv_org_adapter = importlib.import_module("iptv_adapters.iptv-org")
m3u_adapter = importlib.import_module("iptv_adapters.m3u")

ADAPTERS = ("auto", "iptv-org", "m3u")
ADAPTER_FUNCTIONS = {
    "iptv-org": iptv_org_adapter.run,
    "m3u": m3u_adapter.run,
}
_converter_argv = m3u_adapter.converter_argv


def _adapter_name(provider: dict, metadata: dict) -> str:
    configured = str(metadata.get("adapter") or "auto").strip().lower()
    if configured == "auto":
        return "m3u" if provider.get("m3u") else "iptv-org"
    if configured not in ADAPTERS:
        raise SystemExit(
            f"provider {provider.get('name')}: metadata.adapter must be one of "
            f"{', '.join(ADAPTERS)} (got {configured!r})")
    if configured == "m3u" and not provider.get("m3u"):
        raise SystemExit(
            f"provider {provider.get('name')}: adapter m3u requires `m3u:`")
    if configured == "iptv-org" and provider.get("m3u"):
        raise SystemExit(
            f"provider {provider.get('name')}: adapter iptv-org cannot use `m3u:`; "
            "use adapter auto or m3u")
    return configured


def generate(sources_path: str, provider_name: str, out_path: str,
             if_missing: bool = False, epg_sites: str = "") -> int:
    try:
        sources = yaml.safe_load(open(sources_path, encoding="utf-8")) or {}
    except OSError as error:
        raise SystemExit(f"{sources_path}: cannot read the source manifest ({error})")
    providers = sources.get("providers") or []
    provider = next((entry for entry in providers
                     if str(entry.get("name") or "") == provider_name), None)
    if provider is None:
        raise SystemExit(f"{sources_path}: no provider named {provider_name!r}")
    if provider.get("url"):
        print(f"{provider_name}: remote url provider, no metadata to generate")
        return 0
    if not provider.get("playlist"):
        print(f"{provider_name}: no playlist, no metadata to generate")
        return 0
    metadata = provider.get("metadata") or {}
    if not isinstance(metadata, dict):
        raise SystemExit(f"provider {provider_name}: metadata must be a mapping")
    adapter = _adapter_name(provider, metadata)
    if if_missing and adapter == "iptv-org" and os.path.exists(out_path):
        print(f"{provider_name}: metadata exists, skipping the fetch")
        return 0
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    return ADAPTER_FUNCTIONS[adapter](provider, metadata, out_path,
                                      sources_path, epg_sites)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", required=True)
    parser.add_argument("--provider", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--if-missing", action="store_true")
    parser.add_argument("--epg-sites", default="")
    args = parser.parse_args(argv)
    return generate(args.sources, args.provider, args.out, args.if_missing,
                    args.epg_sites)


if __name__ == "__main__":
    sys.exit(main())
