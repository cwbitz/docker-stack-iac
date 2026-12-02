"""Coverage for ``scripts/iptv_adapters/iptv-org/fetch_iptv_metadata.py``.

The module reads and writes with PyYAML, which the test interpreter does not
provide, so it is loaded with a stub for that import; ``build`` works on plain
API payloads.
"""
from __future__ import annotations

import http.client
import importlib.util
import io
import pathlib
import sys
import types
import urllib.error

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "iptv_adapters" / "iptv-org" / "fetch_iptv_metadata.py"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("fetch_iptv_metadata", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()

API = {
    "channels": [
        {"id": "BabyFirst.us", "name": "BabyFirst", "country": "US",
         "categories": ["kids"], "is_nsfw": False, "closed": None},
        {"id": "CartoonNetwork.us", "name": "Cartoon Network", "country": "US",
         "categories": ["animation", "kids"], "is_nsfw": False, "closed": None},
        {"id": "Gone.us", "name": "Gone", "country": "US", "categories": ["kids"],
         "is_nsfw": False, "closed": "2024-01-01"},
        {"id": "Blocked.us", "name": "Blocked", "country": "US",
         "categories": ["kids"], "is_nsfw": False, "closed": None},
        {"id": "NoStreams.us", "name": "NoStreams", "country": "US",
         "categories": ["kids"], "is_nsfw": False, "closed": None},
    ],
    "streams": [
        {"channel": "BabyFirst.us", "feed": "Spanish", "url": "http://192.0.2.1:8000/a",
         "quality": "1080p", "labels": [], "referrer": None, "user_agent": None},
        {"channel": "BabyFirst.us", "feed": "Spanish", "url": "https://cdn.example/es.m3u8",
         "quality": "720p", "labels": [], "referrer": None, "user_agent": None},
        {"channel": "BabyFirst.us", "feed": "US", "url": "https://cdn.example/us.m3u8",
         "quality": "720p", "labels": ["Geo-blocked"], "referrer": None, "user_agent": None},
        {"channel": "CartoonNetwork.us", "feed": "SD", "url": "https://cdn.example/cn.m3u8",
         "quality": None, "labels": [], "referrer": None, "user_agent": None},
        {"channel": "Blocked.us", "feed": "SD", "url": "https://cdn.example/x.m3u8",
         "quality": None, "labels": [], "referrer": None, "user_agent": None},
        {"channel": "NoStreams.us", "feed": "SD", "url": "rtmp://example/x",
         "quality": None, "labels": [], "referrer": None, "user_agent": None},
    ],
    "feeds": [
        {"channel": "BabyFirst.us", "id": "Spanish", "name": "Spanish", "is_main": False,
         "languages": ["spa"], "broadcast_area": ["c/US", "r/HISPAM"]},
        {"channel": "BabyFirst.us", "id": "US", "name": "US", "is_main": True,
         "languages": ["eng"], "broadcast_area": ["c/US"]},
        {"channel": "CartoonNetwork.us", "id": "SD", "name": "SD", "is_main": True,
         "languages": ["eng"], "broadcast_area": ["c/US"]},
        {"channel": "Blocked.us", "id": "SD", "name": "SD", "is_main": True,
         "languages": ["eng"], "broadcast_area": ["c/US"]},
        {"channel": "NoStreams.us", "id": "SD", "name": "SD", "is_main": True,
         "languages": ["eng"], "broadcast_area": ["c/US"]},
    ],
    "guides": [
        {"channel": "BabyFirst.us", "feed": "Spanish", "site": "example.tv",
         "site_id": "1", "lang": "es", "sources": []},
    ],
    "logos": [
        {"channel": "BabyFirst.us", "feed": None, "in_use": True, "width": 452,
         "height": 95, "url": "https://img.example/bf.png"},
    ],
    "languages": [{"code": "spa", "name": "Spanish"}, {"code": "eng", "name": "English"}],
    "countries": [
        {"name": "United States", "code": "US"},
        {"name": "Brazil", "code": "BR"},
    ],
    "categories": [
        {"id": "kids", "name": "Kids"},
        {"id": "animation", "name": "Animation"},
    ],
    "blocklist": [{"channel": "Blocked.us", "reason": "dmca"}],
}


def build(excluded=frozenset({"Interactive", "Religious", "Shop", "XXX"}), sites=frozenset()):
    return MODULE.build(API, excluded, sites)


def by_tvg(entries):
    return {entry["tvg_id"]: entry for entry in entries}


def test_one_entry_per_channel_and_feed():
    entries = by_tvg(build())
    assert set(entries) == {"BabyFirst.us@Spanish", "BabyFirst.us@US",
                            "CartoonNetwork.us@SD"}
    assert entries["BabyFirst.us@Spanish"]["streams"]
    assert len(entries["BabyFirst.us@Spanish"]["streams"]) == 2


def test_closed_blocked_and_streamless_channels_are_dropped():
    entries = by_tvg(build())
    assert "Gone.us@SD" not in entries
    assert "Blocked.us@SD" not in entries
    assert "NoStreams.us@SD" not in entries


def test_the_feed_broadcast_area_sets_the_country():
    api = dict(API)
    api["streams"] = API["streams"] + [
        {"channel": "BabyFirst.us", "feed": "Brazil", "url": "https://cdn.example/br.m3u8",
         "quality": None, "labels": [], "referrer": None, "user_agent": None},
    ]
    api["feeds"] = API["feeds"] + [
        {"channel": "BabyFirst.us", "id": "Brazil", "name": "Brazil", "is_main": False,
         "languages": ["por"], "broadcast_area": ["c/BR"]},
    ]
    entries = by_tvg(MODULE.build(api, frozenset(), frozenset()))
    brazil = entries["BabyFirst.us@Brazil"]
    assert brazil["country_code"] == "BR"
    assert brazil["name"] == "BabyFirst Brazil"
    assert brazil["is_main_feed"] is False


def test_a_region_or_multi_country_area_keeps_the_channel_country():
    assert MODULE.feed_country({"broadcast_area": ["r/HISPAM"]}, "US") == "US"
    assert MODULE.feed_country({"broadcast_area": ["c/US", "r/HISPAM"]}, "US") == "US"
    assert MODULE.feed_country({"broadcast_area": ["c/DE", "c/AT"]}, "DE") == "DE"
    assert MODULE.feed_country({"broadcast_area": []}, "US") == "US"


def test_a_single_country_area_wins_even_when_the_id_is_a_label():
    assert MODULE.feed_country({"broadcast_area": ["c/TW"]}, "SG") == "TW"
    assert MODULE.feed_country({"broadcast_area": ["c/HU"]}, "ES") == "HU"


def test_the_main_feed_keeps_the_channel_name_and_country():
    entries = by_tvg(build())
    assert entries["BabyFirst.us@US"]["name"] == "BabyFirst"
    assert entries["BabyFirst.us@US"]["country_code"] == "US"


def test_the_primary_stream_is_not_chosen_here():
    entry = by_tvg(build())["BabyFirst.us@Spanish"]
    assert [row["url"] for row in entry["streams"]] == [
        "http://192.0.2.1:8000/a", "https://cdn.example/es.m3u8"]


def test_a_guide_site_allowlist_drops_unlisted_guides():
    assert by_tvg(build())["BabyFirst.us@Spanish"]["epg"]["site"] == "example.tv"
    assert by_tvg(build(sites=frozenset({"i.mjh.nz"})))["BabyFirst.us@Spanish"]["epg"] is None


def test_excluded_categories_drop_the_channel():
    entries = by_tvg(build(excluded=frozenset({"Kids"})))
    assert "CartoonNetwork.us@SD" in entries
    assert "BabyFirst.us@Spanish" not in entries


def test_read_json_resumes_a_truncated_response(monkeypatch):
    calls = []

    class Truncated:
        status = 200

        def __init__(self, body):
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, size=-1):
            body, self._body = self._body, b""
            if not body:
                return b""
            raise http.client.IncompleteRead(body[:6], 10)

    def fake_urlopen(request, timeout=None):
        calls.append(request)
        if len(calls) == 1:
            return Truncated(b'{"ok": true}')
        return io.BytesIO(b" true}")

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(MODULE.time, "sleep", lambda *_: None)
    assert MODULE.read_json("https://example.test/channels.json") == {"ok": True}
    assert len(calls) == 2
    assert calls[1].get_header("Range") == "bytes=6-"


def test_read_json_gives_up_after_the_last_attempt(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout=None):
        calls.append(request)
        raise urllib.error.URLError("connection reset")

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(MODULE.time, "sleep", lambda *_: None)
    with pytest.raises(SystemExit):
        MODULE.read_json("https://example.test/streams.json", attempts=3)
    assert len(calls) == 3
