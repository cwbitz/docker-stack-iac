"""Regression guard for the exact-tvg_id guide mapping.

Name-based matching strips the ``[CC]`` country tag, so ``[TH] Channel 5`` and
``[TH] Channel 8`` match the first same-named guide entry from another country.
The deploy assigns by exact ``tvg_id`` instead; the plugin's name-based write
actions stay manual panel operations rather than scheduled tasks.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
PLUGINS = ROOT / "inventory/host_vars/example/.config/dispatcharr/plugins.yml"
SCHEDULES = ROOT / "roles/hms/tasks/dispatcharr_epg_schedules_tasks.yml"
TASKS = ROOT / "roles/hms/tasks/dispatcharr_tasks.yml"
MATCH = ROOT / "roles/hms/tasks/dispatcharr_epg_match_tasks.yml"


def test_name_based_writes_are_manual_only() -> None:
    plugins = PLUGINS.read_text(encoding="utf-8")
    schedules = SCHEDULES.read_text(encoding="utf-8")

    assert not re.search(r"^\s*name_matching:", plugins, re.MULTILINE)
    assert not re.search(r"^\s*auto_match:", plugins, re.MULTILINE)
    assert not re.search(r"^\s*heal_apply:", plugins, re.MULTILINE)
    assert '"auto_match"' not in schedules
    assert '"heal_apply"' not in schedules
    assert "epg_janitor_auto_match" in schedules
    assert "epg_janitor_heal_apply" in schedules


def test_manual_matching_keeps_the_country_tag() -> None:
    text = PLUGINS.read_text(encoding="utf-8")

    assert re.search(r"^\s*ignore_geographic_tags:\s*false\s*$", text, re.MULTILINE)


def test_deploy_matches_the_guide_before_the_refresh() -> None:
    text = TASKS.read_text(encoding="utf-8")

    source = text.index("include_tasks: dispatcharr_epg_source_tasks.yml")
    match = text.index("include_tasks: dispatcharr_epg_match_tasks.yml")
    refresh = text.index('name: "Dispatcharr | Refresh from the managed host now"')

    assert source < match < refresh


def test_match_uses_the_channel_tvg_id_not_its_name() -> None:
    text = MATCH.read_text(encoding="utf-8")

    assert "channel.tvg_id" in text
    assert "channel.name" not in text
    assert "batch-set-epg" in text
