"""Coverage for the iptv_checker -> dead-channel denylist mapping."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "prune_iptv_dead.py"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("prune_iptv_dead", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def result(status, url, channel_id=1):
    return {"status": status, "stream_url": url, "channel_id": channel_id}


def test_a_channel_is_dead_only_when_every_stream_is_dead():
    catalog = [
        {"tvg_id": "A.us@SD", "url": "https://a.example/live.m3u8"},
        {"tvg_id": "B.us@SD", "url": "https://b.example/live.m3u8"},
        {"tvg_id": "C.us@SD", "url": "https://c.example/live.m3u8"},
    ]
    rows = [
        result("Dead", "https://a.example/live.m3u8", 1),
        result("Dead", "https://b.example/live.m3u8", 2),
        result("Alive", "https://b.example/backup.m3u8", 2),
        result("Skipped", "https://c.example/live.m3u8", 3),
    ]
    dead, urls, channels = MODULE.dead_channel_ids(rows, catalog)
    assert dead == {"A.us@SD"}
    assert urls == {"https://a.example/live.m3u8"}
    assert channels == 1


def test_a_missing_result_keeps_the_channel():
    catalog = [{"tvg_id": "A.us@SD", "url": "https://a.example/live.m3u8"}]
    dead, _, _ = MODULE.dead_channel_ids([], catalog)
    assert dead == set()


def test_a_dead_url_that_is_not_in_the_catalog_marks_nothing():
    catalog = [{"tvg_id": "A.us@SD", "url": "https://a.example/live.m3u8"}]
    dead, urls, channels = MODULE.dead_channel_ids(
        [result("Dead", "https://old.example/live.m3u8")], catalog)
    assert dead == set()
    assert urls == {"https://old.example/live.m3u8"}
    assert channels == 1


def test_status_matching_is_case_insensitive():
    catalog = [{"tvg_id": "A.us@SD", "url": "https://a.example/live.m3u8"}]
    dead, _, _ = MODULE.dead_channel_ids(
        [result("dead", "https://a.example/live.m3u8")], catalog)
    assert dead == {"A.us@SD"}


def test_a_proxied_url_is_normalized_before_matching():
    catalog = [{"tvg_id": "A.us@SD", "url": "https://a.example/live/x.m3u8?token=1"}]
    referer_map = {
        "proxy_base": "http://iptv-referer",
        "mappings": [{"id": "a", "prefix": "https://a.example/live/"}],
    }
    dead, urls, _ = MODULE.dead_channel_ids(
        [result("Dead", "http://iptv-referer/a/x.m3u8?token=1")], catalog, referer_map)
    assert dead == {"A.us@SD"}
    assert urls == {"https://a.example/live/x.m3u8?token=1"}


def test_normalize_url_leaves_an_unmapped_url_alone():
    referer_map = {
        "proxy_base": "http://iptv-referer",
        "mappings": [{"id": "a", "prefix": "https://a.example/live/"}],
    }
    assert MODULE.normalize_url("https://b.example/live.m3u8", referer_map) == \
        "https://b.example/live.m3u8"
    assert MODULE.normalize_url("http://iptv-referer/missing/x.m3u8", referer_map) == \
        "http://iptv-referer/missing/x.m3u8"
