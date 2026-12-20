#!/usr/bin/env python3
"""Rewrite an M3U before Dispatcharr imports it.

The rewrite keeps one ``group-title`` category per entry and assigns a stable
``tvg-chno`` from a persistent channel-number map, so Dispatcharr's Provider
numbering pins every channel to the same number across M3U refreshes.

A single-value group (a country, a hand-curated list) is left untouched.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from iptv_names import base_name  # noqa: E402

GROUP = re.compile(r'\bgroup-title="([^"]*)"')


def read(source: str) -> str:
    if source.startswith(("http://", "https://")):
        request = urllib.request.Request(source, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=120) as response:
            return response.read().decode("utf-8", "replace")
    with open(source, encoding="utf-8") as handle:
        return handle.read()


def split_entry(line: str) -> tuple[str, str]:
    """Split an ``#EXTINF`` line at the first comma outside quotes."""
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == "," and not quoted:
            return line[:index], line[index + 1:]
    return line, ""


def attr(head: str, name: str) -> str:
    match = re.search(rf'\b{name}="([^"]*)"', head)
    return match.group(1) if match else ""


def set_attr(head: str, name: str, value: str) -> str:
    pattern = re.compile(rf'\b{name}="[^"]*"')
    if pattern.search(head):
        return pattern.sub(f'{name}="{value}"', head, count=1)
    return f'{head} {name}="{value}"'


def split_blocks(text: str) -> tuple[list[str], list[list[str]]]:
    prefix: list[str] = []
    entries: list[list[str]] = []
    current: list[str] | None = None
    for raw in text.splitlines():
        line = raw.rstrip("\r")
        if line.startswith("#EXTINF"):
            if current:
                entries.append(current)
            current = [line]
        elif current is None:
            if line.strip():
                prefix.append(line)
        else:
            current.append(line)
            if line.strip() and not line.startswith("#"):
                entries.append(current)
                current = None
    if current:
        entries.append(current)
    return prefix, entries


def rewrite_groups(head: str, prefer: list[str], seen: set[str]) -> tuple[str, bool]:
    match = GROUP.search(head)
    if not match:
        return head, False
    categories = [part.strip() for part in match.group(1).split(";") if part.strip()]
    if len(categories) <= 1:
        seen.add(match.group(1))
        return head, False
    chosen = next((name for name in prefer if name in categories), categories[0])
    seen.add(chosen)
    return GROUP.sub(f'group-title="{chosen}"', head, count=1), True


def load_channel_map(path: str) -> dict[str, int]:
    if not os.path.isfile(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        payload = json.load(handle) or {}
    raw = payload.get("channels") if isinstance(payload, dict) else None
    if not isinstance(raw, dict):
        sys.exit(f"{path} must contain a 'channels' mapping")
    channels: dict[str, int] = {}
    seen: dict[int, str] = {}
    for key, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            sys.exit(f"{path}: channel {key!r} has invalid number {value!r}")
        if value in seen:
            sys.exit(f"{path}: channel number {value} is shared by {seen[value]!r} and {key!r}")
        seen[value] = key
        channels[str(key)] = value
    return channels


def save_channel_map(path: str, channels: dict[str, int]) -> None:
    directory = os.path.dirname(path) or "."
    os.makedirs(directory, exist_ok=True)
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump({"channels": dict(sorted(channels.items()))}, handle,
                  indent=2, ensure_ascii=False)
        handle.write("\n")
    os.replace(temporary, path)


def entry_key(head: str, tail: list[str], name: str) -> str:
    tvg_id = attr(head, "tvg-id").strip()
    if tvg_id:
        return tvg_id
    url = next((line.strip() for line in tail
                if line.strip() and not line.startswith("#")), "")
    if url:
        return f"url:{url}"
    return f"name:{name}"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="M3U path or URL")
    parser.add_argument("--out", required=True)
    parser.add_argument("--channel-map", required=True,
                        help="persistent JSON map of tvg_id to channel number")
    parser.add_argument("--prefer", default="",
                        help="comma-separated categories to prefer when a channel lists several")
    parser.add_argument("--single-category", action=argparse.BooleanOptionalAction,
                        default=True,
                        help="rewrite a compound group-title to one category")
    parser.add_argument("--include", default="",
                        help="keep only entries whose base name matches this regex")
    args = parser.parse_args(argv)

    prefer = [part.strip() for part in args.prefer.split(",") if part.strip()]
    try:
        include = re.compile(args.include, re.I) if args.include else None
    except re.error as error:
        sys.exit(f"--include is not a valid regex: {error}")
    existed = os.path.isfile(args.channel_map)
    channels = load_channel_map(args.channel_map)
    next_number = max(channels.values(), default=0) + 1
    prefix, entries = split_blocks(read(args.input))
    seen: set[str] = set()
    rewritten = 0
    records = []
    for entry in entries:
        head, name = split_entry(entry[0])
        if include and not include.search(base_name(name)):
            continue
        head, changed = (rewrite_groups(head, prefer, seen)
                         if args.single_category else (head, False))
        rewritten += 1 if changed else 0
        records.append((head, name, entry[1:], entry_key(head, entry[1:], name)))

    assigned = 0
    out_lines = list(prefix)
    for head, name, tail, key in records:
        number = channels.get(key)
        if number is None:
            number = next_number
            next_number += 1
            channels[key] = number
            assigned += 1
        head = set_attr(head, "tvg-chno", str(number))
        out_lines.append(f"{head},{name}")
        out_lines.extend(tail)
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out_lines).rstrip("\n") + "\n")
    if assigned or not existed:
        save_channel_map(args.channel_map, channels)
    print(json.dumps({"entries": len(records),
                      "entries_seen": len(entries),
                      "entries_rewritten": rewritten,
                      "groups": len(seen),
                      "channels": len(channels),
                      "new_channels": assigned}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
