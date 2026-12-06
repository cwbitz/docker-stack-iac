#!/usr/bin/env python3
"""Rewrite an M3U before Dispatcharr imports it.

Two transforms, both native to Dispatcharr's provider numbering:

* a compound ``group-title`` (``Animation;Kids;Religious``) keeps one category,
  so the panel gets single-category groups;
* with ``--sort-by-name`` the entries are ordered by the effective display name
  (``[CC] Name``, the same normalization ``apply_channel_names.py`` applies) and
  carry a sequential ``tvg-chno`` per channel, so Provider numbering yields a
  globally alphabetical channel order.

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

from iptv_names import base_name, display_name, natural_key  # noqa: E402

GROUP = re.compile(r'\bgroup-title="([^"]*)"')
CHNO = re.compile(r'\btvg-chno="[^"]*"')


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


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, help="M3U path or URL")
    parser.add_argument("--out", required=True)
    parser.add_argument("--prefer", default="",
                        help="comma-separated categories to prefer when a channel lists several")
    parser.add_argument("--single-category", action=argparse.BooleanOptionalAction,
                        default=True,
                        help="rewrite a compound group-title to one category")
    parser.add_argument("--sort-by-name", action="store_true",
                        help="order entries by the effective display name and set tvg-chno")
    parser.add_argument("--name-format", default="[{cc}] {name}",
                        help="display-name template used for the sort key")
    parser.add_argument("--include", default="",
                        help="keep only entries whose display name matches this regex")
    args = parser.parse_args(argv)

    prefer = [part.strip() for part in args.prefer.split(",") if part.strip()]
    try:
        include = re.compile(args.include, re.I) if args.include else None
    except re.error as error:
        sys.exit(f"--include is not a valid regex: {error}")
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
        key = display_name(attr(head, "tvg-id"), name, args.name_format)
        records.append((key, head, name, entry[1:]))

    if args.sort_by_name:
        records.sort(key=lambda item: (natural_key(item[0]), item[0].casefold()))

    out_lines = list(prefix)
    numbers: dict[str, int] = {}
    for _, head, name, tail in records:
        if args.sort_by_name:
            tvg_id = attr(head, "tvg-id")
            key = tvg_id or f"__{len(numbers)}"
            if key not in numbers:
                numbers[key] = len(numbers) + 1
            head = set_attr(head, "tvg-chno", str(numbers[key]))
        out_lines.append(f"{head},{name}")
        out_lines.extend(tail)
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write("\n".join(out_lines).rstrip("\n") + "\n")
    print(json.dumps({"entries": len(records),
                      "entries_seen": len(entries),
                      "entries_rewritten": rewritten,
                      "groups": len(seen),
                      "sorted": bool(args.sort_by_name)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
