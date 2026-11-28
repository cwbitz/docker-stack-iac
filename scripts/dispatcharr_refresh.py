#!/usr/bin/env python3
"""Refresh the provider data and reconcile Dispatcharr from the managed host.

Usage: dispatcharr_refresh.py --config <dir> --api-url <url> --api-key-file <file>
                              [--provider iptv-org] [--check]

One implementation of the data path: the deploy runs it and the host timer runs
the same file. `--check` only regenerates the local files.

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
import urllib.error
import urllib.parse
import urllib.request

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import audit_iptv_hosts as audits  # noqa: E402
import build_iptv_playlists as playlists  # noqa: E402
import dispatcharr_failover as failover  # noqa: E402
import fetch_iptv_metadata as fetcher  # noqa: E402

PAGE = 10000
TIMEOUT = 120
HLS_PROFILE_NAME = "FFmpeg (HLS)"
HLS_INPUT_OPTIONS = "-extension_picky 0 -allowed_extensions ALL"
RADIO_PROFILE_NAME = "FFmpeg (Radio)"
RADIO_PARAMETERS = (
    "-fflags +genpts+discardcorrupt "
    "-f lavfi -i color=c=black:s=640x360:r=1 "
    "-user_agent {userAgent} -i {streamUrl} "
    "-map 0:v -map 1:a -c:v libx264 -preset ultrafast -tune zerolatency "
    "-pix_fmt yuv420p -g 25 -c:a aac -b:a 128k -max_interleave_delta 100K "
    "-mpegts_flags +pat_pmt_at_frames+resend_headers+initial_discontinuity "
    "-f mpegts pipe:1"
)
INPUT_MARKER = "-i {streamUrl}"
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


def reload_playlists(config, provider):
    meta_path = os.path.join(config, provider, "metadata.yml")
    policy_path = os.path.join(config, provider, "playlist-policy.yml")
    out_dir = os.path.join(config, provider)
    epg_path = os.path.join(config, "epg", "channels.yml")
    referer_path = os.path.join(config, "nginx-iptv", "referers.yml")

    entries = fetcher.build(fetcher.load_api(fetcher.DEFAULT_API),
                            set(fetcher.DEFAULT_EXCLUDED.split(",")), set())
    with open(meta_path, "w", encoding="utf-8") as handle:
        yaml.safe_dump(entries, handle, allow_unicode=True, sort_keys=False,
                       default_flow_style=False, width=4096)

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
    excluded_hls_hosts = playlists.excluded_stream_hosts(
        policy, policy_path, "hls_relaxed_hosts")
    confirmations = int(policy.get("dead_host_confirmations") or audits.DEFAULT_CONFIRMATIONS)
    dead = audits.dead_hosts(health, confirmations)
    audits.write_dead_hosts(dead_path, dead, health)
    entries = playlists.drop_excluded_streams(entries, excluded_hosts + dead)
    entries = playlists.dedupe_stream_urls(entries)
    overrides_path = os.path.join(out_dir, "stream-overrides.yml")
    overrides = playlists.load_stream_overrides(overrides_path)
    audit = playlists.load_override_audit(
        os.path.join(out_dir, playlists.OVERRIDES_AUDIT))
    override_report = {}
    entries = playlists.apply_stream_overrides(
        entries, overrides, strict=False, report=override_report,
        dead_urls=audit["dead_urls"])
    override_report["audit_generated_at"] = audit["generated_at"]
    override_report_path = playlists.write_override_report(out_dir, override_report)
    countries = playlists.CountryIndex(
        entries, playlists.load_country_overrides(policy, entries))
    base = [entry for entry in entries
            if entry.get("group") not in excluded and playlists.stream_urls(entry)]
    lineups = playlists.build_lineups(
        base, countries, policy,
        {entry.get("group") for entry in entries if entry.get("group")})
    referer_map = playlists.load_referer_map(referer_path)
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
        "host_health": {"hosts": len(unique_hosts), "dead": len(dead),
                        "confirmations": confirmations},
        "hls_relaxed_hosts": excluded_hls_hosts,
        "dead_stream_hosts": dead,
    }


def hls_parameters(base):
    """The FFmpeg parameters with the relaxed HLS input options in front of -i."""
    if HLS_INPUT_OPTIONS in base:
        return base
    if INPUT_MARKER not in base:
        raise SystemExit(f"the FFmpeg profile has no {INPUT_MARKER!r} placeholder")
    return base.replace(INPUT_MARKER, f"{HLS_INPUT_OPTIONS} {INPUT_MARKER}", 1)


def ensure_hls_profile(api):
    """Create or refresh the HLS-relaxed profile; return (id, base parameters)."""
    profiles = {row["name"]: row
                for row in failover._rows(api._request("GET", "/api/core/streamprofiles/"))}
    if "FFmpeg" not in profiles:
        raise SystemExit("the panel has no FFmpeg stream profile to derive from")
    parameters = hls_parameters(profiles["FFmpeg"].get("parameters") or "")
    existing = profiles.get(HLS_PROFILE_NAME)
    if existing:
        if (existing.get("parameters") or "") != parameters:
            api._request("PATCH", f"/api/core/streamprofiles/{existing['id']}/",
                         {"parameters": parameters})
        return existing["id"]
    created = api._request("POST", "/api/core/streamprofiles/", {
        "name": HLS_PROFILE_NAME, "command": "ffmpeg", "parameters": parameters,
        "is_active": True})
    return created["id"]


def is_hls(url):
    path = urllib.parse.urlsplit(str(url or "")).path.lower()
    return path.endswith((".m3u8", ".m3u"))


def is_local_stream(url):
    """A stream served by the panel itself (the could_not_dispatch slate)."""
    return (urllib.parse.urlsplit(str(url or "")).hostname or "").lower() in LOCAL_STREAM_HOSTS


def assign_hls_profile(api, profile_id, hosts):
    """Give the HLS profile to the channels whose whole stream chain is HLS.

    An input option of the HLS demuxer aborts a plain MPEG-TS source, so a
    channel that carries one keeps the default profile.
    """
    if not hosts:
        return {"assigned": 0, "cleared": 0}
    urls = {row["id"]: row.get("url") or ""
            for row in api.list(f"/api/channels/streams/?page_size={PAGE}")}
    counts = {"assigned": 0, "cleared": 0}
    channels = api.list(f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all")
    for channel in channels:
        chain = [urls.get(stream_id, "") for stream_id in channel.get("streams") or []]
        chain = [url for url in chain if url and not is_local_stream(url)]
        wanted = (bool(chain)
                  and all(is_hls(url) for url in chain)
                  and any(playlists.host_excluded(playlists.stream_host(url), hosts)
                          for url in chain))
        current = channel.get("stream_profile_id")
        if wanted and current != profile_id:
            api._request("PATCH", f"/api/channels/channels/{channel['id']}/",
                         {"stream_profile_id": profile_id})
            counts["assigned"] += 1
        elif not wanted and current == profile_id:
            api._request("PATCH", f"/api/channels/channels/{channel['id']}/",
                         {"stream_profile_id": None})
            counts["cleared"] += 1
    return counts


def ensure_radio_profile(api):
    """Create or refresh the synthetic-video profile used for audio-only streams."""
    profiles = {row["name"]: row
                for row in failover._rows(api._request("GET", "/api/core/streamprofiles/"))}
    if "FFmpeg" not in profiles:
        raise SystemExit("the panel has no FFmpeg stream profile to derive from")
    existing = profiles.get(RADIO_PROFILE_NAME)
    if existing:
        if (existing.get("parameters") or "") != RADIO_PARAMETERS:
            api._request("PATCH", f"/api/core/streamprofiles/{existing['id']}/",
                         {"parameters": RADIO_PARAMETERS})
        return existing["id"]
    created = api._request("POST", "/api/core/streamprofiles/", {
        "name": RADIO_PROFILE_NAME, "command": "ffmpeg",
        "parameters": RADIO_PARAMETERS, "is_active": True})
    return created["id"]


def assign_radio_profile(api, profile_id, tvg_ids):
    """Give the radio profile to the declared audio-only channels, clear the rest."""
    wanted = {str(tvg_id) for tvg_id in tvg_ids if str(tvg_id).strip()}
    if not wanted:
        return {"assigned": 0, "cleared": 0}
    counts = {"assigned": 0, "cleared": 0}
    for channel in api.list(f"/api/channels/channels/?page_size={PAGE}&visibility_filter=all"):
        tvg_id = channel.get("tvg_id") or ""
        current = channel.get("stream_profile_id")
        if tvg_id in wanted and current != profile_id:
            api._request("PATCH", f"/api/channels/channels/{channel['id']}/",
                         {"stream_profile_id": profile_id})
            counts["assigned"] += 1
        elif tvg_id not in wanted and current == profile_id:
            api._request("PATCH", f"/api/channels/channels/{channel['id']}/",
                         {"stream_profile_id": None})
            counts["cleared"] += 1
    return counts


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
    """Enable every channel the base playlist declares in the base profile.

    The M3U sync creates a channel even when an existing row kept a disabled
    base-profile membership, so a channel can sit in the playlist and stay
    absent from every output until its membership is enabled.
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
    parser.add_argument("--api-url", required=True)
    parser.add_argument("--api-key-file", required=True)
    parser.add_argument("--provider", default="iptv-org")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--max-streams", type=int, default=3)
    args = parser.parse_args(argv)

    api_key = open(args.api_key_file, encoding="utf-8").read().strip()
    if not api_key:
        print("empty API key file", file=sys.stderr)
        return 1

    sources = yaml.safe_load(
        open(os.path.join(args.config, "sources.yml"), encoding="utf-8")) or {}
    account = next(provider for provider in sources.get("providers") or []
                   if provider.get("playlist"))
    provider_dir = os.path.join(args.config, args.provider)
    generated = reload_playlists(args.config, args.provider)
    summary = {"provider": args.provider,
               **{name: generated[name]
                  for name in ("entries", "base", "lineups", "guide", "host_health",
                               "hls_relaxed_hosts", "stream_overrides",
                               "radio_channels")}}
    if args.check:
        print(json.dumps(summary, indent=1))
        return 0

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
    summary["hls_profile"] = assign_hls_profile(
        api, ensure_hls_profile(api), generated["hls_relaxed_hosts"])
    if generated.get("radio_channels"):
        summary["radio_profile"] = assign_radio_profile(
            api, ensure_radio_profile(api), generated["radio_channels"])
    summary["repair"] = repair_channels(api, ids[account["profile"]])
    summary["orphan_prune"] = prune_orphan_streams(api, account_id)
    summary["checksum"] = checksum
    print(json.dumps(summary, indent=1, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
