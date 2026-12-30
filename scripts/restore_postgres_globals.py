#!/usr/bin/env python3
"""Restore PostgreSQL cluster globals without altering existing roles.

Reads a ``pg_dumpall --globals-only`` file, creates only roles that are absent
on the target cluster (with their attributes and password hash from the
backup), and leaves existing roles untouched. Role memberships and other
cluster-level statements are replayed as-is.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

IDENT = r'"(?:[^"]|"")*"|[A-Za-z_][A-Za-z0-9_$]*'
CREATE_RE = re.compile(rf"^CREATE ROLE (?P<ident>{IDENT});\s*$")
ALTER_RE = re.compile(rf"^ALTER ROLE (?P<ident>{IDENT})(?:\s|\s+IN\s+DATABASE\b).*;\s*$")


def unquote(ident: str) -> str:
    if ident.startswith('"') and ident.endswith('"'):
        return ident[1:-1].replace('""', '"')
    return ident


def filter_globals(text: str, existing: set[str]) -> tuple[str, list[str]]:
    kept: list[str] = []
    created: set[str] = set()
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        stripped = line.strip()
        if stripped.startswith("\\restrict") or stripped.startswith("\\unrestrict"):
            continue
        match = CREATE_RE.match(line)
        if match:
            role = unquote(match.group("ident"))
            if role not in existing:
                created.add(role)
                kept.append(raw)
            continue
        match = ALTER_RE.match(line)
        if match:
            role = unquote(match.group("ident"))
            if role not in existing:
                kept.append(raw)
            continue
        kept.append(raw)
    return "".join(kept), sorted(created)


def run_docker(args: list[str], stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=False,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("globals_file")
    parser.add_argument("--container", default="postgres")
    parser.add_argument("--user", default="postgres")
    parser.add_argument("--database", default="postgres")
    args = parser.parse_args()

    try:
        text = Path(args.globals_file).read_text(encoding="utf-8")
    except OSError as exc:
        print(f"cannot read globals dump: {exc}", file=sys.stderr)
        return 2

    query = run_docker(
        [
            "exec",
            args.container,
            "psql",
            "-U",
            args.user,
            "-d",
            args.database,
            "-Atc",
            "SELECT rolname FROM pg_roles",
        ]
    )
    if query.returncode != 0:
        print(f"cannot query roles on {args.container}: {query.stderr.strip()}", file=sys.stderr)
        return query.returncode
    existing = {line.strip() for line in query.stdout.splitlines() if line.strip()}

    sql, created = filter_globals(text, existing)
    if not created:
        print("Restore postgres globals: all roles already exist; skipped")
        return 0

    result = run_docker(
        [
            "exec",
            "-i",
            args.container,
            "psql",
            "-U",
            args.user,
            "-d",
            args.database,
            "-v",
            "ON_ERROR_STOP=1",
        ],
        stdin=sql,
    )
    if result.returncode != 0:
        print(f"restoring globals failed: {result.stderr.strip()}", file=sys.stderr)
        return result.returncode
    print("Restore postgres globals: created roles " + ", ".join(created))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
