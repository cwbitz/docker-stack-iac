#!/usr/bin/env python3
"""Keep ``playbooks/list.yml`` in sync with the deployed UI containers.

Every compose service that exposes a Traefik ``Host(...)`` router is a web UI:
it must have a ``list_meta`` entry (role/path/user/note) and a slot in
``list_order`` so ``make list`` shows it in a stable, logical order. Adding a
new UI container without both fails ``make lint``.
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
META_RE = re.compile(r"^      ([A-Za-z0-9_.-]+):\n        role:", re.M)
API_ONLY_CONTAINERS = {
    "fluent-bit",
    "flow-collector",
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

    meta = set(META_RE.findall(text))
    order_block = re.search(r"    list_order:\n((?:      - .*\n)+)", text)
    if not order_block:
        print("check_list_meta: list_order is missing", file=sys.stderr)
        return 1
    order = [entry.strip()[2:] for entry in order_block.group(1).strip().splitlines()]
    order_set = set(order)

    ui = ui_containers(root)
    missing_meta = sorted(set(ui) - meta)
    missing_order = sorted(meta - order_set)
    stray_order = sorted(order_set - meta)

    problems = []
    for name in missing_meta:
        problems.append(
            f"UI container '{name}' ({ui[name]}) has no list_meta entry; add one "
            f"to {LIST} and a slot in list_order"
        )
    for name in missing_order:
        problems.append(
            f"list_meta entry '{name}' has no list_order slot in {LIST}"
        )
    for name in stray_order:
        problems.append(
            f"list_order names '{name}', but {LIST} has no list_meta entry for it"
        )

    if problems:
        for problem in problems:
            print(f"check_list_meta: {problem}", file=sys.stderr)
        return 1

    print(
        f"check_list_meta: OK ({len(ui)} UI containers, {len(meta)} list_meta "
        f"entries, {len(order)} ordered)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
