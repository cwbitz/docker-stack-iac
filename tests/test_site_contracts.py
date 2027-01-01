from __future__ import annotations

import pathlib
import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_example_apps_has_no_null_role_sections() -> None:
    doc = yaml.safe_load((ROOT / "inventory/host_vars/example/apps.yml").read_text(encoding="utf-8"))
    for role, section in (doc.get("apps") or {}).items():
        assert isinstance(section, dict), f"apps.{role} must be a mapping, got {type(section).__name__}"


def test_site_mandatory_container_preflight_skips_non_mapping_roles() -> None:
    text = (ROOT / "playbooks/site.yml").read_text(encoding="utf-8")
    block = text.split('Preflight | Reject a switch on a mandatory container', 1)[1].split('\n\n', 1)[0]
    assert "select('mapping')" in block


def _walk_tasks(node: object):
    if isinstance(node, list):
        for item in node:
            yield from _walk_tasks(item)
    elif isinstance(node, dict):
        if "delegate_to" in node:
            yield node
        for key in ("tasks", "pre_tasks", "post_tasks", "handlers", "block", "rescue", "always"):
            if key in node:
                yield from _walk_tasks(node[key])


def test_localhost_delegated_tasks_disable_ansible_become() -> None:
    for sub in ("roles", "playbooks"):
        for path in sorted((ROOT / sub).rglob("*.yml")):
            doc = yaml.safe_load(path.read_text(encoding="utf-8"))
            for task in _walk_tasks(doc):
                if str(task.get("delegate_to", "")).strip() == "localhost":
                    tvars = task.get("vars") or {}
                    assert tvars.get("ansible_become") is False, (
                        f"{path.relative_to(ROOT)} task {task.get('name')!r} missing vars.ansible_become: false"
                    )

