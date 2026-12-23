#!/usr/bin/env python3
"""Populate channel profiles from iptv-org's category/language playlists.

The panel has no native set intersection, so this reads the dimension M3Us
(``categories/<slug>.m3u``, ``languages/<slug>.m3u``, optionally
``countries/<cc>.m3u``), intersects their ``tvg-id`` sets, and enables exactly
that intersection in the named channel profile. The profiles come from the
``channel_profiles`` mapping in the Dispatcharr ``config.yml``:

    channel_profiles:
      iptv-org.kids-en:
        categories: [animation, family, kids]
        languages: [eng]

Categories are unioned, then languages and countries are intersected.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from iptv_names import country as country_code

DEFAULT_BASE = "https://iptv-org.github.io/iptv"
TVG_ID = re.compile(r'tvg-id="([^"]+)"')


def tvg_ids(url: str, attempts: int = 3, timeout: float = 120) -> set[str]:
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                text = response.read().decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as error:
            sys.exit(f"{url}: HTTP {error.code}")
        except urllib.error.URLError as error:
            if attempt == attempts:
                sys.exit(f"{url}: {error.reason}")
            print(f"{url}: {error.reason}; retrying ({attempt}/{attempts})", file=sys.stderr)
            time.sleep(2 * attempt)
    return {match.group(1).strip() for match in TVG_ID.finditer(text)}


def slugs(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.split(",")
    return [str(part).strip() for part in value if str(part).strip()]


def union(kind: str, values: list[str], base: str, name: str) -> set[str]:
    result: set[str] = set()
    for slug in values:
        ids = tvg_ids(f"{base}/{kind}/{slug.lower()}.m3u")
        result |= ids
        print(f"{name}: {kind}/{slug}: {len(ids)}", file=sys.stderr)
    print(f"{name}: {kind} union: {len(result)}", file=sys.stderr)
    return result


def selection(name: str, entry: dict, base: str) -> set[str]:
    categories = slugs(entry.get("categories"))
    languages = slugs(entry.get("languages"))
    countries = slugs(entry.get("countries"))
    excluded = slugs(entry.get("exclude_categories"))
    if not categories and not languages and not countries:
        sys.exit(f"channel_profiles.{name}: declare categories, languages or countries")

    dimensions = []
    if categories:
        dimensions.append(union("categories", categories, base, name))
    if countries:
        dimensions.append(union("countries", countries, base, name))
    if languages:
        dimensions.append(union("languages", languages, base, name))

    selected = set(dimensions[0])
    for ids in dimensions[1:]:
        selected &= ids
    print(f"{name}: intersection: {len(selected)} channels", file=sys.stderr)
    if not selected:
        sys.exit(f"channel_profiles.{name}: the intersection is empty; refusing to empty the profile")

    if excluded:
        removed = union("categories", excluded, base, name)
        selected -= removed
        print(f"{name}: after exclude_categories: {len(selected)} channels", file=sys.stderr)
    return selected


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--profile", default="", help="apply only this profile")
    parser.add_argument("--m3u-base", default=DEFAULT_BASE)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    import yaml

    payload = yaml.safe_load(open(args.config, encoding="utf-8")) or {}
    profiles = payload.get("channel_profiles") or {}
    if not isinstance(profiles, dict):
        sys.exit(f"{args.config}: `channel_profiles` must be a mapping")
    if args.profile:
        profiles = {args.profile: profiles.get(args.profile)}
        if profiles[args.profile] is None:
            sys.exit(f"{args.config}: no channel_profiles entry named {args.profile!r}")
    if not profiles:
        print(json.dumps({"profiles": 0, "changed": 0}, indent=1))
        return 0

    base = args.api_url.rstrip("/")
    key = open(args.api_key_file, encoding="utf-8").read().strip()

    def call(method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(
            base + path, data=data, method=method,
            headers={"X-API-Key": key, "Accept": "application/json",
                     "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as response:
            return json.loads(response.read() or b"{}")

    def rows(path):
        out = []
        while path:
            page = call("GET", path)
            out.extend(page.get("results", []) if isinstance(page, dict) else page)
            nxt = page.get("next") if isinstance(page, dict) else None
            path = nxt[len(base):] if nxt and nxt.startswith(base) else None
        return out

    channels = rows("/api/channels/channels/?page_size=10000&visibility_filter=all")
    groups = {row["id"]: row.get("name")
              for row in rows("/api/channels/groups/?page_size=1000")}
    existing = {row.get("name"): row for row in rows("/api/channels/profiles/")}
    changed = 0
    details = {}
    for name, entry in profiles.items():
        entry = entry or {}
        selected = selection(name, entry, args.m3u_base)
        patterns = []
        for pattern in entry.get("exclude_names") or []:
            try:
                patterns.append(re.compile(str(pattern), re.IGNORECASE))
            except re.error as error:
                sys.exit(f"channel_profiles.{name}: invalid exclude_names pattern "
                         f"{pattern!r}: {error}")
        profile = existing.get(name)
        if profile is None:
            if args.dry_run:
                print(f"would create profile {name!r}", file=sys.stderr)
                details[name] = {"created": True, "channels": len(selected)}
                continue
            profile = call("POST", "/api/channels/profiles/",
                           {"name": name, "start_empty": True})
            print(f"created profile {name!r} ({profile['id']})", file=sys.stderr)

        current = rows(f"/api/channels/channels/?channel_profile_id={profile['id']}"
                       f"&page_size=10000&visibility_filter=all")
        current_ids = {row["id"] for row in current}
        matched = [row for row in channels
                   if str(row.get("tvg_id") or "").strip() in selected]
        allowed_groups = {value.lower() for value in
                          slugs(entry.get("categories"))}
        if allowed_groups:
            in_groups = [row for row in matched
                         if str(groups.get(row.get("channel_group_id")) or "").lower()
                         in allowed_groups]
            if len(in_groups) != len(matched):
                print(f"{name}: group filter removed {len(matched) - len(in_groups)} channels",
                      file=sys.stderr)
            matched = in_groups
        allowed_countries = {value.upper() for value in slugs(entry.get("countries"))}
        if allowed_countries:
            in_countries = [row for row in matched
                            if country_code(row.get("tvg_id"),
                                            row.get("effective_name")) in allowed_countries]
            if len(in_countries) != len(matched):
                print(f"{name}: country filter removed {len(matched) - len(in_countries)} channels",
                      file=sys.stderr)
            matched = in_countries
        target_ids = {row["id"] for row in matched
                      if not any(pattern.search(str(row.get("effective_name")
                                                   or row.get("name") or ""))
                                 for pattern in patterns)}
        if patterns and len(target_ids) != len(matched):
            print(f"{name}: exclude_names removed {len(matched) - len(target_ids)} channels",
                  file=sys.stderr)
        details[name] = {"channels": len(target_ids), "changed": current_ids != target_ids}
        if current_ids == target_ids:
            print(f"{name}: already converged ({len(target_ids)} channels)", file=sys.stderr)
            continue
        changes = [{"channel_id": row["id"],
                    "enabled": row["id"] in target_ids} for row in channels]
        changed += 1
        print(f"{name}: {len(channels)} channels, enable {len(target_ids)}, "
              f"disable {len(channels) - len(target_ids)}", file=sys.stderr)
        if args.dry_run:
            continue
        for start in range(0, len(changes), 500):
            call("PATCH", f"/api/channels/profiles/{profile['id']}/channels/bulk-update/",
                 {"channels": changes[start:start + 500]})
    print(json.dumps({"profiles": len(profiles), "changed": changed,
                      "details": details}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
