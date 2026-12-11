#!/usr/bin/env python3
"""Keep ``playbooks/list.yml`` in sync with the deployed UI containers.

Every compose service that exposes a Traefik ``Host(...)`` router is a web UI:
it must have a ``list_meta`` entry with ``path``, ``user``, ``password`` and
``note``, so ``make list`` shows every deployed UI. The table is sorted
alphabetically by container, so ``list_meta`` order carries no meaning.
"""
from __future__ import annotations

import glob
import os
import re
import sys

LIST = "playbooks/list.yml"
TEMPLATES = "roles/*/templates/*/docker-compose.yml.j2"

SERVICE_RE = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$")
CONTAINER_RE = re.compile(r"container_name:\s*([^\s]+)")
META_RE = re.compile(r"^      ([A-Za-z0-9_.-]+):\n((?:        .*\n)+)", re.M)
FIELD_RE = re.compile(r"^        ([a-z_]+):", re.M)
REQUIRED_FIELDS = {"path", "user", "password", "note"}
API_ONLY_CONTAINERS = {
    "fluent-bit",
    "nextcloud_push",
    "nextcloud_whiteboard",
    "remnawave-subscription-page",
}


def ui_containers(root: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for path in glob.glob(os.path.join(root, TEMPLATES)):
        in_services = False
        name = None
        container = None
        has_host = False

        def flush() -> None:
            if name and has_host and container and "{{" not in container:
                if container not in API_ONLY_CONTAINERS:
                    found[container] = path

        with open(path, encoding="utf-8") as handle:
            for line in handle:
                if line.strip() == "services:":
                    in_services = True
                    continue
                if line.lstrip().startswith("{%"):
                    continue
                if in_services and line.strip() and not line.startswith(" "):
                    in_services = False
                if not in_services:
                    continue
                match = SERVICE_RE.match(line)
                if match:
                    flush()
                    name = match.group(1)
                    container = None
                    has_host = False
                    continue
                match = CONTAINER_RE.search(line)
                if match:
                    container = match.group(1).strip("\"'")
                if "traefik.http.routers." in line and ".rule=Host(" in line:
                    has_host = True
            flush()
    return found


def main(root: str) -> int:
    path = os.path.join(root, LIST)
    try:
        text = open(path, encoding="utf-8").read()
    except OSError as exc:
        print(f"check_list_meta: cannot read {LIST}: {exc}", file=sys.stderr)
        return 1

    section = re.search(r"^    list_meta:\n(.*?)(?=^  \S|\Z)", text, re.M | re.S)
    blocks = dict(META_RE.findall(section.group(1))) if section else {}
    meta = set(blocks)

    ui = ui_containers(root)
    missing_meta = sorted(set(ui) - meta)

    problems = []
    for name in missing_meta:
        problems.append(
            f"UI container '{name}' ({ui[name]}) has no list_meta entry; add one "
            f"to {LIST} with path, user, password and note"
        )

    for name, block in sorted(blocks.items()):
        missing_fields = sorted(REQUIRED_FIELDS - set(FIELD_RE.findall(block)))
        if missing_fields:
            problems.append(
                f"list_meta entry '{name}' is missing: {', '.join(missing_fields)}"
            )

    if problems:
        for problem in problems:
            print(f"check_list_meta: {problem}", file=sys.stderr)
        return 1

    print(
        f"check_list_meta: OK ({len(ui)} UI containers, {len(meta)} list_meta "
        f"entries, alphabetical by container)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
