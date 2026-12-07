"""Coverage for the Dispatcharr channel-name policy."""
from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "apply_channel_names.py"


def _load():
    spec = importlib.util.spec_from_file_location("apply_channel_names", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def test_the_policy_reads_the_freshly_synced_row_name():
    channel = {
        "tvg_id": "AXNBlack.us@CzechRepublic",
        "name": "AXN Black (United States) CzechRepublic",
        "effective_name": "[US] AXN Black (United States) CzechRepublic",
    }
    assert MODULE.target_name(channel, {}, "[{cc}] {name}") == (
        "[CZ] AXN Black (United States) CzechRepublic")


def test_an_override_wins_verbatim():
    channel = {"tvg_id": "AXNBlack.us@CzechRepublic", "name": "ignored"}
    assert MODULE.target_name(
        channel, {"AXNBlack.us@CzechRepublic": " [US] Pinned "},
        "[{cc}] {name}") == "[US] Pinned"


def test_a_synced_name_without_a_country_stays_unprefixed():
    channel = {"tvg_id": "", "name": "Local Channel (1080p)"}
    assert MODULE.target_name(channel, {}, "[{cc}] {name}") == "Local Channel"


def test_an_empty_row_name_falls_back_to_the_effective_name():
    channel = {
        "tvg_id": "TCM.us@East",
        "name": "",
        "effective_name": "[US] Turner Classic Movies",
    }
    assert MODULE.target_name(channel, {}, "[{cc}] {name}") == (
        "[US] Turner Classic Movies")
