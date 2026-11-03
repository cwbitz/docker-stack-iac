"""Coverage for ``scripts/check_list_meta.py``.

The checker keeps ``playbooks/list.yml`` in sync with the compose services that
expose a Traefik Host router, so a new UI container cannot silently disappear
from ``make list``.
"""
from __future__ import annotations

import pathlib
import subprocess
import sys

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "check_list_meta.py"

LIST = """---
vars:
    list_order:
      - a
    list_meta:
      a:
        role: infra
"""

IN_SYNC = """---
vars:
    list_order:
      - a
      - b
    list_meta:
      a:
        role: infra
      b:
        role: infra
"""

COMPOSE = """services:
  b:
    image: example/b:1
    container_name: b
    labels:
      - "traefik.http.routers.b.rule=Host(`b.example.com`)"
"""


def run(root: pathlib.Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), str(root)],
        capture_output=True,
        text=True,
        check=False,
    )


def write(root: pathlib.Path, name: str, content: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def test_reports_missing_meta(tmp_path: pathlib.Path) -> None:
    write(tmp_path, "playbooks/list.yml", LIST)
    write(tmp_path, "roles/x/templates/x/docker-compose.yml.j2", COMPOSE)
    result = run(tmp_path)
    assert result.returncode == 1
    assert "UI container 'b'" in result.stderr


def test_accepts_in_sync_tree(tmp_path: pathlib.Path) -> None:
    write(tmp_path, "playbooks/list.yml", IN_SYNC)
    write(tmp_path, "roles/x/templates/x/docker-compose.yml.j2", COMPOSE)
    result = run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "OK" in result.stdout


def test_reports_missing_order(tmp_path: pathlib.Path) -> None:
    write(
        tmp_path,
        "playbooks/list.yml",
        IN_SYNC.replace("      - b\n", "").replace("      b:\n        role: infra\n", ""),
    )
    write(tmp_path, "roles/x/templates/x/docker-compose.yml.j2", COMPOSE)
    result = run(tmp_path)
    assert result.returncode == 1
    assert "UI container 'b'" in result.stderr


def test_reports_stray_order(tmp_path: pathlib.Path) -> None:
    write(
        tmp_path,
        "playbooks/list.yml",
        IN_SYNC.replace("      - b\n", "      - b\n      - c\n"),
    )
    write(tmp_path, "roles/x/templates/x/docker-compose.yml.j2", COMPOSE)
    result = run(tmp_path)
    assert result.returncode == 1
    assert "'c'" in result.stderr

def test_ignores_jinja_control_lines(tmp_path: pathlib.Path) -> None:
    compose = COMPOSE.replace(
        "    container_name: b\n",
        "{% if feeds | length == 0 %}\n    container_name: b\n{% endif %}\n",
    )
    write(tmp_path, "playbooks/list.yml", IN_SYNC)
    write(tmp_path, "roles/x/templates/x/docker-compose.yml.j2", compose)
    result = run(tmp_path)
    assert result.returncode == 0, result.stderr
    assert "1 UI containers" in result.stdout
