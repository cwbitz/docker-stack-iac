#!/usr/bin/env python3
"""Drop duplicate programme entries from the generated XMLTV guide.

The guide is line-oriented: the grabber writes one <channel> or <programme> per
line. A site can return the same programme twice; Dispatcharr imports both and
the duplicated rows stay in the guide. This keeps the first occurrence of a
programme (same channel, start, stop and title) and leaves everything else
byte-identical. It runs before the daily refresh, skips a guide that is still
being written (recent mtime or no closing </tv>), and replaces the file
atomically.
"""
from __future__ import annotations

import argparse
import fcntl
import os
import re
import subprocess
import sys
import tempfile
import time

PROGRAMME = re.compile(r"^<programme\b([^>]*)>")
ATTRIBUTE = re.compile(r'([A-Za-z_:][-A-Za-z0-9_:.]*)="([^"]*)"')
TITLE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.S)


def volume_path(volume: str) -> str:
    result = subprocess.run(
        ["docker", "volume", "inspect", "-f", "{{.Mountpoint}}", volume],
        check=True, capture_output=True, text=True)
    mount = result.stdout.strip()
    if not mount:
        raise SystemExit(f"docker reports no mountpoint for volume {volume}")
    return os.path.join(mount, "guide.xml")


def programme_key(line: str) -> tuple[str, str, str, str] | None:
    match = PROGRAMME.match(line)
    if not match:
        return None
    attributes = dict(ATTRIBUTE.findall(match.group(1)))
    channel = attributes.get("channel")
    start = attributes.get("start")
    stop = attributes.get("stop")
    if not channel or not start or not stop:
        return None
    title = TITLE.search(line)
    return channel, start, stop, title.group(1) if title else ""


def dedupe(source: str) -> int:
    directory = os.path.dirname(source)
    seen: set[tuple[str, str, str, str]] = set()
    removed = 0
    with open(source, encoding="utf-8", errors="surrogateescape") as handle:
        lines = handle.readlines()
    if not lines or not lines[-1].rstrip().endswith("</tv>"):
        print("guide is incomplete; skipped")
        return 0
    with tempfile.NamedTemporaryFile(
            "w", encoding="utf-8", errors="surrogateescape", dir=directory,
            delete=False) as target:
        temporary = target.name
        for line in lines:
            key = programme_key(line)
            if key is not None:
                if key in seen:
                    removed += 1
                    continue
                seen.add(key)
            target.write(line)
        target.flush()
        os.fsync(target.fileno())
    if removed:
        os.chmod(temporary, 0o644)
        os.replace(temporary, source)
    else:
        os.unlink(temporary)
    return removed


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--volume", default="epg_public")
    parser.add_argument("--min-age-seconds", type=int, default=600)
    parser.add_argument("--lock", default="/run/epg-guide-dedupe.lock")
    args = parser.parse_args()

    lock = open(args.lock, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("another run is in progress")
        return 0

    guide = volume_path(args.volume)
    if not os.path.isfile(guide):
        print(f"no guide at {guide}")
        return 0
    age = time.time() - os.path.getmtime(guide)
    if age < args.min_age_seconds:
        print(f"guide is {age:.0f}s old; skipped")
        return 0
    removed = dedupe(guide)
    print(f"removed {removed} duplicate programme(s) from {guide}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
