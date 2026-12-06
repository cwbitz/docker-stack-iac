#!/usr/bin/env python3
"""Refresh the M3U source and re-apply the channel policy inside Dispatcharr.

Runs inside the Dispatcharr container from a systemd timer:

1. fetch every provider URL, rewrite its groups/order and write the local copy;
2. refresh the M3U account when the copy's checksum changed, then wait for it;
3. run ``assign_stream_profiles.py``, ``build_profile_channels.py`` and
   ``apply_channel_names.py`` so new/removed channels converge immediately.

The deploy performs the same steps; this script exists so a host can follow the
upstream playlist without a control-node run.
"""
from __future__ import annotations

import argparse
import fcntl
import glob
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

import yaml

DEFAULT_CONFIG = "/data/import/config/config.yml"
DEFAULT_API = "http://127.0.0.1:9191"
DEFAULT_KEY = "/data/import/api.key"
DEFAULT_SCRIPTS = "/data/import/scripts"
REFRESH_TIMEOUT = 1800
REFRESH_POLL = 5


def log(message: str) -> None:
    print(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {message}", flush=True)


def api(base: str, key: str, method: str, path: str, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        base + path, data=data, method=method,
        headers={"X-API-Key": key, "Accept": "application/json",
                 "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=120) as response:
        payload = response.read()
        return json.loads(payload) if payload else {}


def rows(base: str, key: str, path: str):
    out = []
    while path:
        page = api(base, key, "GET", path)
        out.extend(page.get("results", []) if isinstance(page, dict) else page)
        nxt = page.get("next") if isinstance(page, dict) else None
        path = nxt[len(base):] if nxt and nxt.startswith(base) else None
    return out


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(scripts: str, script: str, argv: list[str]) -> None:
    command = [sys.executable, os.path.join(scripts, script), *argv]
    log(f"run {script}")
    subprocess.run(command, check=True)


def rewrite(provider: dict, config: dict, scripts: str) -> tuple[str, bool]:
    groups = config.get("channel_groups") or {}
    single = bool(groups.get("single_category", True))
    sort = bool(groups.get("sort_by_name", True))
    backup_streams = provider.get("backup_streams")
    include = str(provider.get("include") or "").strip()
    if not (single or sort or backup_streams or include):
        return "", False
    out = os.path.join("/data/import/config", f"{provider['name']}.m3u")
    argv = [sys.executable, os.path.join(scripts, "rewrite_m3u_groups.py"),
            "--input", provider["url"], "--out", out,
            "--prefer", ",".join(str(x) for x in groups.get("prefer") or []),
            "--name-format", str((config.get("channel_names") or {}).get("format")
                                 or "[{cc}] {name}")]
    if sort:
        argv.append("--sort-by-name")
    if not single:
        argv.append("--no-single-category")
    if include:
        argv += ["--include", include]
    log(f"rewrite {provider['name']}")
    subprocess.run(argv, check=True, stdout=subprocess.DEVNULL)
    return out, True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default=DEFAULT_CONFIG)
    parser.add_argument("--api-url", default=DEFAULT_API)
    parser.add_argument("--api-key-file", default=DEFAULT_KEY)
    parser.add_argument("--scripts-dir", default=DEFAULT_SCRIPTS)
    args = parser.parse_args(argv)

    lock_path = "/data/import/refresh.lock"
    with open(lock_path, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            log("another refresh is running; exiting")
            return 0

        config = yaml.safe_load(open(args.config, encoding="utf-8")) or {}
        providers = config.get("providers") or []
        key = open(args.api_key_file, encoding="utf-8").read().strip()
        accounts = rows(args.api_url, key, "/api/m3u/accounts/")
        summary = {"providers": [], "changed": 0}
        local_playlists = {}

        for provider in providers:
            local, rewritten = rewrite(provider, config, args.scripts_dir)
            local_playlists[provider["name"]] = local or provider["url"]
            account = next((a for a in accounts if a.get("name") == provider["name"]), None)
            if account is None:
                log(f"account {provider['name']!r} not found")
                return 1
            record = {"name": provider["name"], "refreshed": False}
            if rewritten:
                checksum = sha256(local)
                current = (account.get("custom_properties") or {}).get("source_sha256", "")
                if checksum != current:
                    log(f"refresh {provider['name']} (checksum changed)")
                    before = account.get("updated_at")
                    api(args.api_url, key, "POST", f"/api/m3u/refresh/{account['id']}/")
                    deadline = time.time() + REFRESH_TIMEOUT
                    while time.time() < deadline:
                        time.sleep(REFRESH_POLL)
                        account = next(a for a in rows(args.api_url, key, "/api/m3u/accounts/")
                                       if a.get("id") == account["id"])
                        if (account.get("status") in ("success", "error")
                                and account.get("updated_at") != before):
                            break
                    if account.get("status") == "error":
                        log(f"refresh failed: {account.get('last_message', 'no detail')}")
                        return 1
                    props = dict(account.get("custom_properties") or {})
                    props.update({"managed_by": "docker-stack-iac", "source_sha256": checksum})
                    api(args.api_url, key, "PATCH",
                        f"/api/m3u/accounts/{account['id']}/", {"custom_properties": props})
                    record["refreshed"] = True
                    summary["changed"] += 1
            summary["providers"].append(record)

        keep = {f"{provider['name']}.m3u" for provider in providers}
        removed = []
        for path in glob.glob("/data/import/config/*.m3u"):
            if os.path.basename(path) not in keep:
                os.remove(path)
                removed.append(os.path.basename(path))
        summary["removed_playlists"] = removed

        run(args.scripts_dir, "attach_backup_streams.py", [
            "--api-url", args.api_url,
            "--api-key-file", args.api_key_file,
            "--config", args.config,
            "--playlist-dir", "/data/import/config",
            "--headers-map", "/data/import/config/stream-headers.json",
            "--referers", "/data/import/config/nginx-iptv/referers.yml",
        ])

        for provider in providers:
            run(args.scripts_dir, "assign_stream_profiles.py", [
                "--api-url", args.api_url,
                "--api-key-file", args.api_key_file,
                "--m3u-url", local_playlists[provider["name"]],
                "--profiles", "/data/import/config/stream-profiles.yml",
                "--config", "/data/import/config/config.yml",
                "--headers-map", "/data/import/config/stream-headers.json",
                "--referers", "/data/import/config/nginx-iptv/referers.yml",
            ])
        run(args.scripts_dir, "build_profile_channels.py", [
            "--api-url", args.api_url,
            "--api-key-file", args.api_key_file,
            "--config", args.config,
        ])
        run(args.scripts_dir, "apply_channel_names.py", [
            "--api-url", args.api_url,
            "--api-key-file", args.api_key_file,
            "--config", args.config,
        ])
        try:
            api(args.api_url, key, "POST",
                "/api/plugins/plugins/could-not-dispatch/run/",
                {"action": "reapply", "params": {}})
        except urllib.error.HTTPError as exc:
            if exc.code != 404:
                log(f"could_not_dispatch reapply failed: HTTP {exc.code}")
        subprocess.run([
            "python", "manage.py", "shell", "-c",
            "from apps.channels.models import Stream; "
            "from core.models import StreamProfile; "
            "p = StreamProfile.objects.filter(name='Proxy').first() "
            "or StreamProfile.objects.filter(name='FFmpeg').first(); "
            "print(Stream.objects.filter(name='Could Not Dispatch')"
            ".update(stream_profile=p))",
        ], cwd="/app", check=False)
        print(json.dumps(summary, indent=1))
        return 0


if __name__ == "__main__":
    sys.exit(main())
