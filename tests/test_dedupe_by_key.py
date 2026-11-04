"""Coverage for the ``dedupe_by_key`` filter plugin.

The filter backs the per-host config merge: a fragment that restates a base list
entry replaces it, which is what keeps a Prometheus ``scrape_configs`` list free
of duplicate job names.
"""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "dedupe_by_key", ROOT / "filter_plugins" / "dedupe_by_key.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()
dedupe_by_key = MODULE.dedupe_by_key


def test_keeps_the_last_entry_per_key():
    items = [
        {"job_name": "base", "scrape_interval": "15s"},
        {"job_name": "other"},
        {"job_name": "base", "scrape_interval": "60s"},
    ]
    assert list(dedupe_by_key(items, "job_name")) == [
        {"job_name": "other"},
        {"job_name": "base", "scrape_interval": "60s"},
    ]


def test_keeps_entries_without_the_key():
    items = [{"static_configs": []}, {"job_name": "a"}, {"targets": []}]
    assert list(dedupe_by_key(items, "job_name")) == items


def test_stable_without_duplicates():
    items = [{"job_name": "a"}, {"job_name": "b"}]
    assert list(dedupe_by_key(items, "job_name")) == items


def test_empty_list():
    assert list(dedupe_by_key([], "job_name")) == []


def test_rejects_a_non_list():
    with pytest.raises(MODULE.AnsibleFilterError):
        dedupe_by_key({"job_name": "a"}, "job_name")


def test_rejects_an_empty_key():
    with pytest.raises(MODULE.AnsibleFilterError):
        dedupe_by_key([], "")
