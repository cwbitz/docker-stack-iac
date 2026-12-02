#!/usr/bin/env python3
"""Refresh the provider data and reconcile Dispatcharr from the managed host.

Usage: dispatcharr_refresh.py --config <dir> --out-dir <dir> --api-url <url>
                              --api-key-file <file> [--provider iptv-org] [--check]

One implementation of the data path: the deploy runs it and the host timer runs
the same file. `--config` holds the operator inputs (policy, stream pins, audit,
referer map); `--out-dir` is the generated data root, so the config tree stays
operator-owned. `--check` only regenerates the local files.

  1. fetch the iptv-org data into the provider's `metadata.yml`
  2. regenerate the base/lineup playlists, the lineup manifest and the guide list
  3. ensure the channel profiles exist
  4. render and upload the M3U, refresh the account and wait for the sync
  5. reconcile the account groups (profile, auto sync, provider numbering)
  6. refresh once more with changed content, so the second sync's cutoff cannot
     fall behind rows the previous import just touched
  7. reconcile the lineup channel membership
  8. attach the declared fallback streams
  9. create channels for streams the sync left behind and delete the rest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import urllib.parse

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audit_iptv_hosts as audits  # noqa: E402
import build_iptv_playlists as playlists  # noqa: E402
import dispatcharr_failover as failover  # noqa: E402
import generate_iptv_metadata as metadata_generator  # noqa: E402

PAGE = 10000

RESOLVER_PROFILE_NAME = "IPTV Resolver"
LEGACY_PROFILE_NAMES = ("IPTV Wrapper",)
YTDLP_PROFILE_NAME = "yt-dlp"
YTDLP_PARAMETERS = ("--hls-use-mpegts "
                    "-f bv*[height<=720]+ba/b[height<=720]/bv*+ba/b "
                    "-o - {streamUrl}")
YTDLP_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com")
RADIO_PROFILE_NAME = "FFmpeg (Radio)"
RADIO_COMMAND = "python3"
RADIO_PARAMETERS = ("/data/refresh/scripts/iptv_stream_resolver.py "
                    "--radio --tvg-id {tvgId} {streamUrl}")
LOCAL_STREAM_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}
REFRESH_WAIT_SECONDS = 1800
EPG_CACHE_TAIL_BYTES = 8192
EPG_CACHE_POLL_SECONDS = 10
EPG_CACHE_TIMEOUT_SECONDS = 900


class Api(failover.Api):
    def list(self, path):
        rows = []
        while path:
            payload = self._request("GET", path)
            rows.extend(failover._rows(payload))
            path = payload.get("next") if isinstance(payload, dict) else None
        return rows

    def account_id(self, name):
        existing = next((row for row in failover._rows(
            self._request("GET", "/api/m3u/accounts/")) if row.get("name") == name), None)
        if existing:
            return existing["id"]
        created = self._request("POST", "/api/m3u/accounts/", {
            "name": name, "account_type": "STD", "is_active": True, "max_streams": 0,
            "auto_enable_new_groups_live": True, "auto_enable_new_groups_vod": False,
            "auto_enable_new_groups_series": False,
        })
        return created["id"]


def wait_for_sync(api, account_id, previous_updated):
    deadline = time.time() + REFRESH_WAIT_SECONDS
    while time.time() < deadline:
        account = api._request("GET", f"/api/m3u/accounts/{account_id}/")
        if account.get("status") == "error":
            raise failover.ApiError(
                f"account refresh failed: {account.get('last_message')}")
        if account.get("status") == "success" and str(account.get("updated_at")) > str(previous_updated):
            return account
        time.sleep(5)
    raise failover.ApiError("account refresh did not finish in time")


def xmltv_cache_complete(path):
    """True when the cached XMLTV file ends with a complete root element.

    Mirrors Dispatcharr's own completeness check without importing its module:
    a truncated download has no closing </tv> in the tail.
    """
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as handle:
            handle.seek(max(0, size - EPG_CACHE_TAIL_BYTES))
            tail = handle.read()
    except OSError:
        return False
    return b"</tv>" in tail


def _wait_epg_source(api, source_id, poll, deadline):
    """Poll one EPG source until it leaves the in-progress states."""
    current = {}
    while time.time() < deadline:
        time.sleep(poll)
        current = api._request("GET", f"/api/epg/sources/{source_id}/")
        status = str(current.get("status") or "")
        if status not in ("parsing", "pending", "downloading"):
            break
    return current


def warm_epg_cache(api, poll=EPG_CACHE_POLL_SECONDS,
                   timeout=EPG_CACHE_TIMEOUT_SECONDS):
    """Download a missing or truncated EPG cache before the channel sync.

    Dispatcharr has no download lock: when the cache is empty, every channel
    program refresh triggered by the M3U sync downloads the same source at once
    and they truncate each other's temporary file. Warming the cache serially
    before the sync keeps that herd from starting. A source already downloading
    is awaited instead of forced, so the warm-up never starts a second download.
    A source that cannot be warmed is recorded and left to its own retry; the
    playlist update continues.
    """
    summary = {"sources": 0, "missing": [], "warmed": [], "failed": []}
    try:
        sources = api.list("/api/epg/sources/")
    except Exception as error:  # noqa: BLE001 - a warm-up must never block the sync
        summary["failed"].append({"source": "list", "error": str(error)})
        return summary
    summary["sources"] = len(sources)
    for source in sources:
        if str(source.get("source_type") or "") != "xmltv":
            continue
        if not source.get("is_active", True):
            continue
        name = str(source.get("name") or source.get("id"))
        source_id = source["id"]
        cached = str(source.get("file_path") or "")
        if cached and xmltv_cache_complete(cached):
            continue
        summary["missing"].append(name)
        deadline = time.time() + timeout
        try:
            current = api._request("GET", f"/api/epg/sources/{source_id}/")
            status = str(current.get("status") or "")
            if status not in ("parsing", "pending", "downloading"):
                api._request("POST", "/api/epg/import/",
                             {"id": source_id, "force": True})
            final = _wait_epg_source(api, source_id, poll, deadline)
            status = str(final.get("status") or "")
            final_path = str(final.get("file_path") or "")
        except Exception as error:  # noqa: BLE001
            summary["failed"].append({"source": name, "error": str(error)})
            continue
        if status == "success" or (final_path and xmltv_cache_complete(final_path)):
            summary["warmed"].append(name)
        else:
            summary["failed"].append({
                "source": name,
                "error": f"status {status or 'unknown'} after {timeout}s",
            })
    return summary


def refresh(api, account_id):
    before = str(api._request("GET", f"/api/m3u/accounts/{account_id}/").get("updated_at") or "")
    api._request("POST", f"/api/m3u/refresh/{account_id}/")
    return wait_for_sync(api, account_id, before)


def render_m3u(channels, marker=None):
    lines = ["#EXTM3U"]
    if marker:
        lines.append(f"# {marker}")
    for channel in channels:
        attrs = [f'tvg-id="{channel["tvg_id"]}"']
        if channel.get("chno") is not None:
            attrs.append(f'tvg-chno="{channel["chno"]}"')
        if channel.get("logo"):
            attrs.append(f'tvg-logo="{channel["logo"]}"')
        attrs.append(f'group-title="{channel.get("group") or "Undefined"}"')
        lines.append(f'#EXTINF:-1 {" ".join(attrs)},{channel["name"]}')
        lines.append(channel["url"])
    return "\n".join(lines) + "\n"


def primary_stream_url(entry):
    """The URL the playlist writer selects as a channel's primary stream."""
    urls = playlists.select_stream_urls(entry)
    return urls[0] if urls else ""


def proxy_channel_ids(entries, referer_map):
    """Channels whose stream URL is rewritten to the referer proxy."""
    proxy_base = str((referer_map or {}).get("proxy_base") or "").rstrip("/")
    if not proxy_base:
        return set()
    prefix = proxy_base + "/"
    excluded = set()
    for entry in entries or ():
        url = playlists.rewrite_url(primary_stream_url(entry), referer_map)
        tvg_id = str(entry.get("tvg_id") or "").strip()
        if tvg_id and url.startswith(prefix):
            excluded.add(tvg_id)
    return excluded


def reload_playlists(config, provider, out_root):
    """Regenerate the provider's artifacts under ``out_root``.

    The operator inputs (``playlist-policy.yml``, ``stream-overrides.yml``, the
    audit and the referer map) stay in ``config``; everything the run produces
    goes to ``out_root/<provider>/`` (metadata, playlists, manifest, reports)
    and ``out_root/epg/`` (the guide list).
    """
    inputs_dir = os.path.join(config, provider)
    out_dir = os.path.join(out_root, provider)
    meta_path = os.path.join(out_dir, "metadata.yml")
    policy_path = os.path.join(inputs_dir, "playlist-policy.yml")
    epg_path = os.path.join(out_root, "epg", "channels.yml")
    referer_path = os.path.join(config, "nginx-iptv", "referers.yml")
    os.makedirs(out_dir, exist_ok=True)

    metadata_generator.generate(os.path.join(config, "sources.yml"), provider,
                                meta_path)
    entries = yaml.safe_load(open(meta_path, encoding="utf-8")) or []

    policy = yaml.safe_load(open(policy_path, encoding="utf-8")) or {}
    excluded = set(policy.get("exclude_categories") or playlists.EXCLUDED_CATEGORIES)
    excluded_hosts = playlists.excluded_stream_hosts(policy, policy_path)
    health_path = os.path.join(out_dir, "host-health.yml")
    dead_path = os.path.join(out_dir, "dead-hosts.txt")
    health = {}
    if os.path.isfile(health_path):
        health = yaml.safe_load(open(health_path, encoding="utf-8")) or {}
    unique_hosts = audits.hosts_of(entries)
    audits.audit(unique_hosts, health)
    with open(health_path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(health, handle, allow_unicode=True, sort_keys=True)
    wrapper_countries = {str(code).strip().upper()
                         for code in (policy.get("wrapper_countries") or [])
                         if str(code).strip()}
    wrapper_channels = [str(tvg_id).strip()
                        for tvg_id in (policy.get("wrapper_channels") or [])
                        if str(tvg_id).strip()]
    wrapper_excludes = {str(tvg_id).strip()
                        for tvg_id in (policy.get("wrapper_exclude_channels") or [])
                        if str(tvg_id).strip()}
    wrapper_all = bool(policy.get("wrapper_all"))
    wrapper_radio_ids = {str(tvg_id).strip()
                         for tvg_id in (policy.get("radio_channels") or [])
                         if str(tvg_id).strip()}
    wrapper_ytdlp_hosts = {str(host).strip().lower()
                           for host in (policy.get("ytdlp_hosts") or [])
                           if str(host).strip()}
    confirmations = int(policy.get("dead_host_confirmations") or audits.DEFAULT_CONFIRMATIONS)
    dead = audits.dead_hosts(health, confirmations)
    audits.write_dead_hosts(dead_path, dead, health)
    overrides_path = os.path.join(inputs_dir, "stream-overrides.yml")
    overrides = playlists.load_stream_overrides(overrides_path)
    protected = playlists.pinned_tvg_ids(entries, overrides)
    entries = playlists.drop_excluded_streams(entries, excluded_hosts + dead, protected)
    stream_health = playlists.load_stream_health(
        os.path.join(inputs_dir, playlists.STREAM_HEALTH))
    entries = playlists.drop_dead_streams(entries, stream_health["dead_urls"], protected)
    entries = playlists.dedupe_stream_urls(entries)
    audit = playlists.load_override_audit(
        os.path.join(inputs_dir, playlists.OVERRIDES_AUDIT))
    override_report = {}
    entries = playlists.apply_stream_overrides(
        entries, overrides, strict=False, report=override_report,
        dead_urls=audit["dead_urls"])
    override_report["audit_generated_at"] = audit["generated_at"]
    override_report_path = playlists.write_override_report(out_dir, override_report)
    entries = playlists.dedupe_display_names(entries)
    countries = playlists.CountryIndex(
        entries, playlists.load_country_overrides(policy, entries))
    base = [entry for entry in entries
            if entry.get("group") not in excluded and playlists.stream_urls(entry)]

    def is_ytdlp_entry(entry):
        host = urllib.parse.urlsplit(primary_stream_url(entry)).hostname or ""
        return any(host == value or host.endswith("." + value)
                   for value in wrapper_ytdlp_hosts)

    referer_map = playlists.load_referer_map(referer_path)
    proxy_ids = set(proxy_channel_ids(base, referer_map))

    wrapper_selected = (
        {entry["tvg_id"] for entry in base if not is_ytdlp_entry(entry)}
        if wrapper_all else
        {entry["tvg_id"] for entry in base
         if (entry.get("country_code") or "").strip().upper() in wrapper_countries})
    wrapper_ids = sorted((wrapper_selected | set(wrapper_channels))
                         - wrapper_excludes - wrapper_radio_ids)

    lineups = playlists.build_lineups(
        base, countries, policy,
        {entry.get("group") for entry in entries if entry.get("group")})
    playlist_dir = os.path.join(out_dir, playlists.PLAYLIST_DIR)
    os.makedirs(playlist_dir, exist_ok=True)
    os.makedirs(os.path.dirname(epg_path), exist_ok=True)
    header = [playlists.GENERATED_MARKER,
              "# One entry per channel; `url` is the selected upstream stream."]
    written = {playlists.BASE_PLAYLIST}
    base_path = os.path.join(playlist_dir, playlists.BASE_PLAYLIST)
    playlists.write_playlist(base_path, base, header, countries, numbered=True,
                             referer_map=referer_map)
    for profile, filename, items, scope in lineups:
        playlists.write_playlist(os.path.join(playlist_dir, filename), items,
                                 header + [f"# Lineup {profile}: {scope}."],
                                 countries, referer_map=referer_map)
        written.add(filename)
    manifest = {profile: f"{playlists.PLAYLIST_DIR}/{filename}"
                for profile, filename, _, _ in lineups}
    with open(os.path.join(out_dir, playlists.MANIFEST), "w", encoding="utf-8") as handle:
        handle.write(playlists.GENERATED_MARKER + "\n")
        handle.write("# Lineup key to playlist file; the deploy prefixes each key with the"
                     " provider\n# name and creates one profile per entry.\n")
        yaml.safe_dump({"lineups": manifest}, handle, allow_unicode=True, sort_keys=True,
                       default_flow_style=False)
    guide = [{"xmltv_id": entry["tvg_id"], "site": entry["epg"]["site"],
              "site_id": entry["epg"].get("site_id", ""),
              "lang": entry["epg"].get("lang", "en"),
              "name": playlists.channel_label(entry, countries),
              "country": countries.name(entry), "language": entry.get("language", ""),
              "group": entry.get("group")}
             for entry in base if entry.get("epg")]
    with open(epg_path, "w", encoding="utf-8") as handle:
        handle.write("# EPG grab list for the base playlist.\n")
        yaml.safe_dump(guide, handle, allow_unicode=True, sort_keys=False,
                       default_flow_style=False)
    playlists.prune_generated(out_dir, playlist_dir, written)
    playlists.write_languages(out_dir, base,
                              playlists.load_language_overrides(policy))
    return {
        "entries": len(entries), "base": len(base), "lineups": len(lineups),
        "guide": len(guide), "base_path": base_path, "manifest": manifest,
        "dir": playlist_dir, "excluded_stream_hosts": excluded_hosts,
        "stream_overrides": override_report,
        "stream_overrides_report": override_report_path,
        "stream_override_ids": sorted(overrides),
        "radio_channels": [str(tvg_id).strip()
                           for tvg_id in (policy.get("radio_channels") or [])
                           if str(tvg_id).strip()],
        "wrapper_channels": wrapper_channels,
        "wrapper_countries": sorted(wrapper_countries),
        "wrapper_all": wrapper_all,
        "wrapper_channel_ids": wrapper_ids,
        "proxy_channels": sorted(proxy_ids),
        "host_health": {"hosts": len(unique_hosts), "dead": len(dead),
                        "confirmations": confirmations},
        "stream_health": {"generated_at": stream_health["generated_at"],
                          "dead_streams": len(stream_health["dead_urls"])},
        "ytdlp_hosts": [str(host).strip()
                        for host in (policy.get("ytdlp_hosts") or YTDLP_HOSTS)
                        if str(host).strip()],
        "dead_stream_hosts": dead,
    }


def is_youtube(url, hosts=YTDLP_HOSTS):
    host = (urllib.parse.urlsplit(str(url or "")).hostname or "").lower()
    return any(host == domain or host.endswith("." + domain)
               for domain in hosts)


def is_local_stream(url):
    """A stream served by the panel itself (the could_not_dispatch slate)."""
    return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower() in LOCAL_STREAM_HOSTS


def ensure_ytdlp_profile(api):
    """Create or refresh the yt-dlp profile used for YouTube live streams."""
    profiles = {row["name"]: row
                for row in failover._rows(api._request("GET", "/api/core/streamprofiles/"))}
    existing = profiles.get(YTDLP_PROFILE_NAME)
    if existing:
        if (existing.get("parameters") or "") != YTDLP_PARAMETERS:
            api._request("PATCH", f"/api/core/streamprofiles/{existing['id']}/",
                         {"parameters": YTDLP_PARAMETERS})
        return existing["id"]
    created = api._request("POST", "/api/core/streamprofiles/", {
        "name": YTDLP_PROFILE_NAME, "command": "yt-dlp",
        "parameters": YTDLP_PARAMETERS, "is_active": True})
    return created["id"]


def assign_stream_profiles(api, resolver_id, ytdlp_id, radio_id,
                           resolver_ids, ytdlp_hosts, radio_ids):
    """Give every channel its one stream profile, in a single pass.

    A declared radio channel keeps the radio profile (the panel's audio path
    cannot play the raw source), a channel whose whole chain is YouTube takes
    yt-dlp (ffmpeg cannot open the watch page), a declared resolver channel
    takes the resolver, and every other channel falls back to the panel
    default, which is the absence of a profile. The local slate stream is not
    part of the chain: the resolver appends it to a declared channel afterwards.
    """
    urls = {row["id"]: row.get("url") or ""
            for row in api.list(f"/api/channels/streams/?page_size={PAGE}")}
    resolvers = {str(tvg_id).strip() for tvg_id in resolver_ids if str(tvg_id).strip()}
    radios = {str(tvg_id).strip() for tvg_id in radio_ids if str(tvg_id).strip()}
    counts = {"resolver": 0, "ytdlp": 0, "radio": 0, "cleared": 0}
    for channel in api.list(
            f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all"):
        tvg_id = str(channel.get("tvg_id") or "").strip()
        chain = [urls.get(stream_id, "") for stream_id in channel.get("streams") or []]
        chain = [url for url in chain if url and not is_local_stream(url)]
        if tvg_id in radios:
            target, kind = radio_id, "radio"
        elif chain and all(is_youtube(url, ytdlp_hosts) for url in chain):
            target, kind = ytdlp_id, "ytdlp"
        elif tvg_id in resolvers:
            target, kind = resolver_id, "resolver"
        else:
            target, kind = None, "cleared"
        if (channel.get("stream_profile_id") or None) == target:
            continue
        api._request("PATCH", f"/api/channels/channels/{channel['id']}/",
                     {"stream_profile_id": target})
        counts[kind] += 1
    return counts


def ensure_radio_profile(api):
    """Create or refresh the wrapper's synthetic-video radio profile."""
    profiles = {row["name"]: row
                for row in failover._rows(api._request("GET", "/api/core/streamprofiles/"))}
    existing = profiles.get(RADIO_PROFILE_NAME)
    body = {
        "name": RADIO_PROFILE_NAME,
        "command": RADIO_COMMAND,
        "parameters": RADIO_PARAMETERS,
        "is_active": True,
    }
    if existing:
        if (existing.get("command") != RADIO_COMMAND
                or (existing.get("parameters") or "") != RADIO_PARAMETERS):
            api._request("PATCH", f"/api/core/streamprofiles/{existing['id']}/", body)
        return existing["id"]
    created = api._request("POST", "/api/core/streamprofiles/", body)
    return created["id"]


def ensure_resolver_profile(api):
    """Create or refresh the stream resolver profile."""
    profiles = {row["name"]: row
                for row in failover._rows(api._request("GET", "/api/core/streamprofiles/"))}
    body = {
        "name": RESOLVER_PROFILE_NAME,
        "command": "python3",
        "parameters": ("/data/refresh/scripts/iptv_stream_resolver.py "
                       "--tvg-id {tvgId} {streamUrl}"),
        "is_active": True,
    }
    existing = profiles.get(RESOLVER_PROFILE_NAME)
    if existing:
        api._request("PATCH", f"/api/core/streamprofiles/{existing['id']}/", body)
        return existing["id"]
    created = api._request("POST", "/api/core/streamprofiles/", body)
    return created["id"]


def prune_stream_profiles(api, names):
    """Delete a superseded stream profile once no channel references it."""
    rows = failover._rows(api._request("GET", "/api/core/streamprofiles/"))
    profiles = {row["name"]: row for row in rows}
    used = {channel.get("stream_profile_id")
            for channel in api.list(
                f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all")}
    removed = []
    for name in names:
        row = profiles.get(name)
        if not row or row["id"] in used:
            continue
        api._request("DELETE", f"/api/core/streamprofiles/{row['id']}/")
        removed.append(name)
    return removed


def ensure_profiles(api, base_name, lineup_names):
    """Create the base and lineup profiles; drop lineups no longer declared."""
    rows = failover._rows(api._request("GET", "/api/channels/profiles/"))
    ids = {row["name"]: row["id"] for row in rows}
    wanted = {base_name} | {f"{base_name}.{name}" for name in lineup_names}
    for name in sorted(wanted - set(ids)):
        created = api._request("POST", "/api/channels/profiles/",
                               {"name": name, "start_empty": True})
        ids[name] = created["id"]
    for name in sorted(set(ids) - wanted):
        if name == base_name or name.startswith(base_name + "."):
            api._request("DELETE", f"/api/channels/profiles/{ids[name]}/")
            ids.pop(name)
    return ids


def ensure_account(api, account, playlist_path, marker, uploads_dir="/data/uploads/m3us"):
    """Point the existing M3U account at the rendered playlist.

    Account creation belongs to the deploy/account task, not to the refresh:
    a missing account means the host was never provisioned and is reported as
    an error instead of being created behind the operator's back.
    """
    with open(playlist_path, encoding="utf-8") as handle:
        playlist = yaml.safe_load(handle)
    rendered = render_m3u(playlist["channels"], marker)
    checksum = hashlib.sha256(rendered.encode()).hexdigest()
    os.makedirs(uploads_dir, exist_ok=True)
    target = os.path.join(uploads_dir, f"{account['name']}.m3u")
    with open(target, "w", encoding="utf-8") as handle:
        handle.write(rendered)
    existing = next((row for row in failover._rows(
        api._request("GET", "/api/m3u/accounts/"))
        if row.get("name") == account["name"]), None)
    if existing is None:
        raise SystemExit(
            f"M3U account {account['name']!r} does not exist; run the deploy "
            "to provision it instead of creating it during a refresh")
    account_id = existing["id"]
    api._request("PATCH", f"/api/m3u/accounts/{account_id}/", {
        "file_path": target,
        "custom_properties": {"managed_by": "docker-stack-iac",
                              "playlist_sha256": checksum},
    })
    return account_id, checksum


def reconcile_groups(api, account_id, profile_id):
    account = api._request("GET", f"/api/m3u/accounts/{account_id}/")
    settings = []
    for relation in account.get("channel_groups") or []:
        current = relation.get("custom_properties") or {}
        ids = [int(value) for value in (current.get("channel_profile_ids") or [])]
        if (not relation.get("enabled") or not relation.get("auto_channel_sync")
                or ids != [profile_id]
                or current.get("channel_numbering_mode") != "provider"):
            merged = dict(current)
            merged.update({"channel_profile_ids": [profile_id],
                           "channel_numbering_mode": "provider"})
            settings.append({
                "channel_group": relation["channel_group"], "enabled": True,
                "auto_channel_sync": True,
                "auto_sync_channel_start": relation.get("auto_sync_channel_start"),
                "auto_sync_channel_end": relation.get("auto_sync_channel_end"),
                "custom_properties": merged})
    if settings:
        api._request("PATCH", f"/api/m3u/accounts/{account_id}/group-settings/",
                     {"group_settings": settings})
    return len(settings)


def reconcile_base_profile(api, base_profile_id, base_path):
    """Reconcile the base profile membership to the base playlist.

    The M3U sync creates a channel even when an existing row kept a disabled
    base-profile membership, so a channel can sit in the playlist and stay
    absent from every output until its membership is enabled. The reverse also
    matters: a channel that left the catalog stays enabled in the base profile
    unless the stale membership is disabled, even after the playlist no longer
    declares it. Reconcile both directions, like the lineup profiles.
    """
    declared = yaml.safe_load(open(base_path, encoding="utf-8"))
    by_tvg = {}
    for row in api.list(f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all"):
        by_tvg.setdefault(row.get("tvg_id") or "", row["id"])
    desired = {by_tvg[entry["tvg_id"]] for entry in declared["channels"]
               if entry["tvg_id"] in by_tvg}
    enabled = {row["id"] for row in api.list(
        f"/api/channels/channels/?channel_profile_id={base_profile_id}"
        f"&page_size={PAGE}&visibility_filter=all")}
    changes = [{"channel_id": channel_id, "enabled": True}
               for channel_id in desired - enabled]
    changes += [{"channel_id": channel_id, "enabled": False}
                for channel_id in enabled - desired]
    if changes:
        api._request("PATCH",
                     f"/api/channels/profiles/{base_profile_id}/channels/bulk-update/",
                     {"channels": changes})
    return len(changes)


def reconcile_lineups(api, ids, base_name, manifest, provider):
    by_tvg = {}
    for row in api.list(f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all"):
        by_tvg.setdefault(row.get("tvg_id") or "", row["id"])
    counts = {}
    for key, relative in manifest.items():
        profile = f"{base_name}.{key}"
        if profile not in ids:
            continue
        declared = yaml.safe_load(open(os.path.join(provider, relative), encoding="utf-8"))
        desired = {by_tvg[entry["tvg_id"]] for entry in declared["channels"]
                   if entry["tvg_id"] in by_tvg}
        enabled = {row["id"] for row in api.list(
            f"/api/channels/channels/?channel_profile_id={ids[profile]}"
            f"&page_size={PAGE}&visibility_filter=all")}
        changes = [{"channel_id": channel_id, "enabled": True} for channel_id in desired - enabled]
        changes += [{"channel_id": channel_id, "enabled": False} for channel_id in enabled - desired]
        if changes:
            api._request("PATCH",
                         f"/api/channels/profiles/{ids[profile]}/channels/bulk-update/",
                         {"channels": changes})
        counts[profile] = len(desired)
    return counts


def prune_excluded_streams(api, hosts):
    """Delete the streams of an excluded host, in every account."""
    if not hosts:
        return 0
    deleted = 0
    for stream in api.list(f"/api/channels/streams/?page_size={PAGE}"):
        if not playlists.host_excluded(playlists.stream_host(stream.get("url")), hosts):
            continue
        try:
            api._request("DELETE", f"/api/channels/streams/{stream['id']}/")
        except failover.ApiError as error:
            if "HTTP 404" not in str(error):
                raise
            continue
        deleted += 1
    return deleted


def repair_channels(api, base_profile_id):
    enabled = set()
    orphans = []
    existing_tvg = {
        row.get("tvg_id") for row in api.list(
            f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all")
        if row.get("tvg_id")
    }
    for account in failover._rows(api._request("GET", "/api/m3u/accounts/")):
        detail = api._request("GET", f"/api/m3u/accounts/{account['id']}/")
        groups = {relation["channel_group"] for relation in detail.get("channel_groups") or []
                  if relation.get("enabled") and relation.get("auto_channel_sync")}
        if not groups:
            continue
        enabled |= groups
        for stream in api.list(f"/api/channels/streams/?m3u_account={account['id']}"
                               f"&unassigned=1&page_size={PAGE}"):
            if (not stream.get("is_stale")
                    and stream.get("channel_group") in groups
                    and stream.get("tvg_id") not in existing_tvg):
                orphans.append(stream["id"])
    created = 0
    for stream_id in orphans:
        try:
            api._request("POST", "/api/channels/channels/from-stream/",
                         {"stream_id": stream_id,
                          "channel_profile_ids": [base_profile_id]})
            created += 1
        except failover.ApiError as error:
            if "HTTP 400" not in str(error):
                raise
    return {"orphans": len(orphans), "created": created}


def prune_orphan_streams(api, account_id):
    """Delete the streams the managed account left without a channel.

    A stream no channel references is dead weight: the sync will re-create it
    from the playlist when the channel is needed, and failover re-attaches the
    declared fallbacks on the next run. Removing them here keeps the account's
    stream list equal to what is actually in use.
    """
    deleted = 0
    for stream in api.list(f"/api/channels/streams/?m3u_account={account_id}"
                           f"&unassigned=1&page_size={PAGE}"):
        try:
            api._request("DELETE", f"/api/channels/streams/{stream['id']}/")
        except failover.ApiError as error:
            if "HTTP 404" not in str(error):
                raise
            continue
        deleted += 1
    return deleted


def reconcile_channel_numbers(api, base_path):
    """Set every declared channel's raw number to the playlist's ``chno``.

    The panel's provider-numbering pass reserves the numbers the channels
    already hold, so moved channels fall back to a free slot and the order
    drifts. Update the channel rows directly (not an override): a number-only
    override makes the panel treat the override as authoritative for every
    field, hiding the channel's EPG assignment.
    """
    declared = yaml.safe_load(open(base_path, encoding="utf-8")) or {}
    ordered = sorted(
        (entry for entry in declared.get("channels") or []
         if entry.get("tvg_id") and entry.get("chno") is not None),
        key=lambda entry: float(entry["chno"]))
    channels = api.list(f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all")
    by_tvg = {}
    for row in channels:
        tvg_id = row.get("tvg_id")
        if tvg_id and tvg_id not in by_tvg:
            by_tvg[tvg_id] = row
    changed = []
    for entry in ordered:
        row = by_tvg.get(entry["tvg_id"])
        if row is None:
            continue
        target = float(entry["chno"])
        current = row.get("channel_number")
        if current is None or float(current) != target:
            changed.append((row["id"], target))
    if not changed:
        return 0
    numbers = [float(row["channel_number"]) for row in channels
               if row.get("channel_number") is not None]
    temporary = (max(numbers) if numbers else 0.0) + 1.0
    temporary_body = [
        {"id": channel_id, "channel_number": temporary + index}
        for index, (channel_id, _) in enumerate(changed)]
    final_body = [{"id": channel_id, "channel_number": target}
                  for channel_id, target in changed]
    for body in (temporary_body, final_body):
        for start in range(0, len(body), 500):
            api._request("PATCH", "/api/channels/channels/edit/bulk/",
                         body[start:start + 500])
    return len(changed)


def dedupe_channels(api, base_path, dry_run=False):
    """Remove auto-created channel rows that duplicate a declared tvg_id.

    A stream that arrived without a channel used to get one of its own even when
    a row with the same tvg_id already existed, which left a second, redundant
    channel in the base profile. Keep the row that carries the streams, absorb
    any stream the duplicate alone had, then drop the duplicate.
    """
    declared = {entry["tvg_id"] for entry in
                (yaml.safe_load(open(base_path, encoding="utf-8")) or {}).get("channels", [])
                if entry.get("tvg_id")}
    grouped = {}
    for row in api.list(f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all"):
        if row.get("tvg_id") in declared:
            grouped.setdefault(row["tvg_id"], []).append(row)
    removed = 0
    merged = 0
    for rows in grouped.values():
        if len(rows) < 2:
            continue
        rows.sort(key=lambda row: (bool(row.get("auto_created")), row["id"]))
        keep, extras = rows[0], [row for row in rows[1:] if row.get("auto_created")]
        if not extras:
            continue
        keep_streams = [row["id"] for row in api.channel_streams(keep["id"])]
        absorb = []
        for extra in extras:
            for row in api.channel_streams(extra["id"]):
                if row["id"] not in keep_streams and row["id"] not in absorb:
                    absorb.append(row["id"])
        if dry_run:
            removed += len(extras)
            merged += len(absorb)
            continue
        if absorb:
            api.set_channel_streams(keep["id"], keep_streams + absorb)
            merged += len(absorb)
        for extra in extras:
            try:
                api._request("DELETE", f"/api/channels/channels/{extra['id']}/")
            except failover.ApiError as error:
                if "HTTP 404" not in str(error):
                    raise
                continue
            removed += 1
    return {"removed": removed, "merged_streams": merged}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--provider", help="generated provider name; defaults to the first playlist provider")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--max-streams", type=int, default=3)
    args = parser.parse_args(argv)

    config_root = os.path.abspath(args.config)
    out_root = os.path.abspath(args.out_dir)
    if out_root == config_root or out_root.startswith(config_root + os.sep):
        parser.error(f"--out-dir {args.out_dir} is inside the config tree; "
                     "generated files must not land in the operator config")

    api_key = open(args.api_key_file, encoding="utf-8").read().strip()
    if not api_key:
        print("empty API key file", file=sys.stderr)
        return 1

    sources = yaml.safe_load(
        open(os.path.join(args.config, "sources.yml"), encoding="utf-8")) or {}
    providers = sources.get("providers") or []
    provider_name = args.provider or next(
        (str(provider.get("name")) for provider in providers
         if provider.get("playlist")), None)
    if not provider_name:
        raise SystemExit("sources.yml: no generated playlist provider; pass --provider")
    account = next((provider for provider in providers
                    if str(provider.get("name")) == provider_name), None)
    if account is None or not account.get("playlist"):
        raise SystemExit(f"sources.yml: no generated playlist provider named {provider_name!r}")
    provider_dir = os.path.join(args.out_dir, provider_name)
    generated = reload_playlists(args.config, provider_name, args.out_dir)
    summary = {"provider": provider_name,
               **{name: generated[name]
                  for name in ("entries", "base", "lineups", "guide", "host_health",
                               "ytdlp_hosts", "stream_overrides",
                               "radio_channels", "wrapper_channels",
                               "wrapper_countries", "wrapper_all",
                               "wrapper_channel_ids", "proxy_channels")}}
    if args.check:
        print(json.dumps(summary, indent=1))
        return 0

    wrapper_ids = {str(tvg_id).strip()
                   for tvg_id in generated.get("wrapper_channel_ids", [])
                   if str(tvg_id).strip()}

    api = Api(args.api_url, api_key)
    ids = ensure_profiles(api, account["profile"], list(generated["manifest"]))
    summary["profiles"] = len(ids)

    account_id, checksum = ensure_account(api, account, generated["base_path"], None)
    summary["epg_cache"] = warm_epg_cache(api)
    refresh(api, account_id)
    summary["excluded_streams"] = prune_excluded_streams(
        api, generated["excluded_stream_hosts"] + generated["dead_stream_hosts"])
    summary["group_changes"] = reconcile_groups(api, account_id, ids[account["profile"]])
    if summary["group_changes"]:
        ensure_account(api, account, generated["base_path"], "resync")
        refresh(api, account_id)

    summary["base_profile"] = reconcile_base_profile(
        api, ids[account["profile"]], generated["base_path"])
    summary["dedupe"] = dedupe_channels(api, generated["base_path"])
    summary["numbers"] = reconcile_channel_numbers(api, generated["base_path"])
    summary["lineups"] = reconcile_lineups(
        api, ids, account["profile"], generated["manifest"], provider_dir)
    fallback_channels = failover.load_channels([generated["base_path"]])
    summary["fallbacks"] = failover.reconcile(
        api, fallback_channels, False, args.max_streams)
    override_only = set(generated.get("stream_override_ids") or []) - set(fallback_channels)
    if override_only:
        summary["primary_overrides"] = failover.reconcile(
            api, failover.load_channels([generated["base_path"]], only=override_only),
            False, args.max_streams)
    summary["repair"] = repair_channels(api, ids[account["profile"]])
    summary["stream_profiles"] = assign_stream_profiles(
        api, ensure_resolver_profile(api), ensure_ytdlp_profile(api),
        ensure_radio_profile(api), wrapper_ids, generated["ytdlp_hosts"],
        generated["radio_channels"])
    summary["legacy_profiles"] = prune_stream_profiles(api, LEGACY_PROFILE_NAMES)
    summary["orphan_prune"] = prune_orphan_streams(api, account_id)
    summary["checksum"] = checksum
    print(json.dumps(summary, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
