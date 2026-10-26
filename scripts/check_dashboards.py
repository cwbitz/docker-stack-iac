#!/usr/bin/env python3
"""Validate the Grafana dashboard templates.

The dashboards are Jinja templates ending in ``.json.j2`` (they carry ``{% raw %}``
blocks so Grafana's ``{{ ... }}`` variables survive rendering), which means an
editor's JSON language server cannot check them. This script does: it renders each
template and parses the result as JSON, so a broken dashboard fails ``make lint``
instead of quietly disappearing from Grafana.

Standard library + jinja2 (an ansible-core dependency). Usage:
``check_dashboards.py [repo root]``; exit 1 with a per-file report on failure.
"""
from __future__ import annotations

import json
import os
import re
import sys

REL = "roles/observability/templates/observability/grafana/dashboards"
RAW_OPEN = "{% raw %}\n"
RAW_CLOSE = "\n{% endraw %}\n"


def render(text: str, flags: dict[str, bool]) -> str:
    """Render a dashboard template.

    ansible-core ships jinja2, but the plain ``python3`` running this script may
    not have it (mise/pipx venvs). The fallback understands the only constructs
    the templates use: ``{% raw %}`` blocks and a single boolean ``{% if %}``.
    """
    try:
        from jinja2 import Environment
    except ImportError:
        body = text.replace(RAW_OPEN, "").replace(RAW_CLOSE, "")

        def pick(match: re.Match[str]) -> str:
            name = match.group(1).strip().split("|")[0].strip()
            return match.group(2) if flags.get(name) else ""

        return re.sub(r"{%\s*if\s+([^%]+)%}(.*?){%\s*endif\s*%}", pick, body, flags=re.S)
    env = Environment(keep_trailing_newline=True)
    return env.from_string(text).render(**flags)


def main(root: str) -> int:
    base = os.path.join(root, REL)
    if not os.path.isdir(base):
        print(f"check_dashboards: {base} not found", file=sys.stderr)
        return 1

    files = sorted(f for f in os.listdir(base) if f.endswith(".json.j2"))
    if not files:
        print(f"check_dashboards: no templates in {base}", file=sys.stderr)
        return 1

    problems: list[str] = []
    seen: set[str] = set()

    def report(message: str) -> None:
        if message not in seen:
            seen.add(message)
            problems.append(message)

    uids: dict[str, str] = {}
    for name in files:
        path = os.path.join(base, name)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()

        if not text.endswith("\n") or text.endswith("\n\n"):
            report(f"{name}: must end with exactly one newline")

        variants = [{"netbird_exporter_enabled": True}, {"netbird_exporter_enabled": False}]
        for index, flags in enumerate(variants):
            try:
                body = render(text, flags)
            except Exception as exc:  # noqa: BLE001 - a template error is a finding
                report(f"{name}: template error ({exc})")
                break
            if body.startswith(RAW_OPEN) and body.endswith(RAW_CLOSE):
                body = body[len(RAW_OPEN):-len(RAW_CLOSE)]
            try:
                dash = json.loads(body)
            except json.JSONDecodeError as exc:
                report(f"{name}: invalid JSON after rendering ({exc})")
                break
            if index:
                continue  # structure is identical for both flag values
            uid = dash.get("uid")
            if not uid:
                report(f"{name}: dashboard has no uid")
            elif uid in uids and uids[uid] != name:
                report(f"{name}: duplicate uid '{uid}' (also in {uids[uid]})")
            else:
                uids[uid] = name
            if not dash.get("title"):
                report(f"{name}: dashboard has no title")
            if dash.get("editable") is not False:
                report(f"{name}: editable must be false (file-provisioned)")
            panels = dash.get("panels")
            if not isinstance(panels, list) or not panels:
                report(f"{name}: no panels")
            # Grafana rejects a datasource that is not pinned to this stack's uid.
            if re.search(r'"uid":\s*"\$\{', body):
                report(f"{name}: unpinned datasource uid survives rendering")

    if problems:
        print(f"check_dashboards: {len(problems)} problem(s)", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        return 1
    print(f"check_dashboards: OK ({len(files)} templates, {len(uids)} dashboards)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
