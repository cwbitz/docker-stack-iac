"""Coverage for ``scripts/dispatcharr_failover.py``.

The module reads its playlists with PyYAML, which the test interpreter does not
provide, so it is loaded with a stub for that import; ``reconcile`` itself talks
to an injected API object.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "dispatcharr_failover.py"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("dispatcharr_failover", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()
PRIMARY = "https://primary.example/live.m3u8"
FALLBACK = "https://backup.example/live.m3u8"


class FakeApi:
    def __init__(self, channels, streams):
        self.channels = channels
        self.streams = streams
        self.created = []
        self.patched = {}

    def list_channels(self):
        return self.channels

    def list_streams(self, tvg_id):
        return [row for row in self.streams if row["tvg_id"] == tvg_id]

    def channel_streams(self, channel_id):
        attached = self.channel_by_id(channel_id)["attached"]
        by_id = {row["id"]: row for row in self.streams}
        return [dict(by_id[stream_id]) for stream_id in attached]

    def channel_by_id(self, channel_id):
        return next(row for row in self.channels if row["id"] == channel_id)

    def create_stream(self, name, url, tvg_id, logo_url):
        row = {"id": 100 + len(self.created), "name": name, "url": url,
               "tvg_id": tvg_id, "logo_url": logo_url}
        self.created.append(row)
        self.streams.append(row)
        return row

    def set_channel_streams(self, channel_id, stream_ids):
        self.patched[channel_id] = list(stream_ids)
        self.channel_by_id(channel_id)["attached"] = list(stream_ids)


def channel(channel_id, tvg_id, attached):
    return {"id": channel_id, "tvg_id": tvg_id, "name": tvg_id,
            "attached": list(attached)}


def stream(stream_id, tvg_id, url, name="primary"):
    return {"id": stream_id, "tvg_id": tvg_id, "url": url, "name": name}


def entry(*alt_urls):
    return {"Tvg.us@SD": {"name": "Channel", "url": PRIMARY, "logo": "",
                          "alt_urls": list(alt_urls)}}


def api_with(attached, streams):
    return FakeApi([channel(1, "Tvg.us@SD", attached)], streams)


def test_an_existing_fallback_stream_is_attached_after_the_primary():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY),
                          stream(11, "Tvg.us@SD", FALLBACK, "Channel (backup)")])
    summary = MODULE.reconcile(api, entry(FALLBACK))
    assert api.patched == {1: [10, 11]}
    assert summary["changed_channels"] == 1
    assert summary["created_streams"] == 0


def test_a_missing_fallback_stream_is_created_once_and_reused():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY)])
    MODULE.reconcile(api, entry(FALLBACK))
    assert [row["url"] for row in api.created] == [FALLBACK]
    assert api.created[0]["name"] == "Channel (backup)"
    assert api.created[0]["tvg_id"] == "Tvg.us@SD"

    MODULE.reconcile(api, entry(FALLBACK))
    assert len(api.created) == 1


def test_a_second_run_is_idempotent():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY),
                          stream(11, "Tvg.us@SD", FALLBACK, "Channel (backup)")])
    MODULE.reconcile(api, entry(FALLBACK))
    api.patched.clear()
    summary = MODULE.reconcile(api, entry(FALLBACK))
    assert api.patched == {}
    assert summary["changed_channels"] == 0
    assert summary["attached_streams"] == 0


def test_check_mode_reports_without_writing():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY)])
    summary = MODULE.reconcile(api, entry(FALLBACK), dry_run=True)
    assert api.created == []
    assert api.patched == {}
    assert summary["created_streams"] == 1
    assert summary["changed_channels"] == 1


def test_a_fallback_that_left_the_playlist_is_detached():
    api = api_with([10, 11], [stream(10, "Tvg.us@SD", PRIMARY),
                              stream(11, "Tvg.us@SD", "https://old.example/x", "Channel (backup)")])
    MODULE.reconcile(api, entry(FALLBACK))
    created_id = api.created[0]["id"]
    assert api.patched == {1: [10, created_id]}


def test_a_channel_missing_from_dispatcharr_is_reported():
    api = FakeApi([], [])
    summary = MODULE.reconcile(api, entry(FALLBACK))
    assert summary["missing_channels"] == ["Tvg.us@SD"]
    assert api.patched == {}


def test_load_channels_merges_playlists_and_drops_the_primary_url(tmp_path, monkeypatch):
    monkeypatch.setattr(MODULE, "yaml", types.SimpleNamespace(safe_load=_playlist_loader))
    first = tmp_path / "a.yml"
    second = tmp_path / "b.yml"
    first.write_text("first", encoding="utf-8")
    second.write_text("second", encoding="utf-8")

    channels = MODULE.load_channels([str(first), str(second)])
    assert channels["Tvg.us@SD"]["alt_urls"] == [
        "https://backup-a.example/live.m3u8",
        "https://backup-b.example/live.m3u8",
    ]
    assert "NoGuide.us@SD" not in channels


def _playlist_loader(handle, *args, **kwargs):
    name = handle.read()
    if name == "first":
        return {"channels": [
            {"name": "Channel", "tvg_id": "Tvg.us@SD", "url": PRIMARY,
             "alt_urls": ["https://backup-a.example/live.m3u8", PRIMARY]},
            {"name": "No fallback", "tvg_id": "NoGuide.us@SD",
             "url": "https://plain.example/live.m3u8"},
        ]}
    return {"channels": [
        {"name": "Channel", "tvg_id": "Tvg.us@SD", "url": PRIMARY,
         "alt_urls": ["https://backup-a.example/live.m3u8",
                      "https://backup-b.example/live.m3u8"]},
    ]}


def test_max_streams_counts_the_primary():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY)])
    summary = MODULE.reconcile(
        api, entry("https://b1.example/x", "https://b2.example/x", "https://b3.example/x"),
        max_streams=3,
    )
    assert [row["url"] for row in api.created] == [
        "https://b1.example/x", "https://b2.example/x"]
    assert summary["created_streams"] == 2


def test_max_streams_zero_keeps_every_declared_fallback():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY)])
    MODULE.reconcile(
        api, entry("https://b1.example/x", "https://b2.example/x", "https://b3.example/x"),
        max_streams=0,
    )
    assert len(api.created) == 3


def test_an_url_dispatcharr_cannot_store_is_skipped():
    long_url = "https://example.com/" + "a" * 2100
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY)])
    summary = MODULE.reconcile(api, entry(long_url, FALLBACK), max_streams=3)
    assert [row["url"] for row in api.created] == [FALLBACK]
    assert summary["skipped_count"] == 1
    assert summary["skipped_urls"] == [long_url]


def test_a_rejected_create_is_skipped_and_the_next_url_still_runs():
    api = api_with([10], [stream(10, "Tvg.us@SD", PRIMARY)])

    def reject(url, name, tvg_id, logo_url):
        raise MODULE.ApiError("POST /api/channels/streams/: HTTP 400 bad url")

    api.create_stream = reject
    summary = MODULE.reconcile(
        api, entry("https://bad.example/x", "https://good.example/y"))
    assert summary["skipped_count"] == 2
    assert summary["created_streams"] == 0


def test_list_channels_walks_every_page():
    class PagedApi(MODULE.Api):
        def __init__(self):
            self.calls = []

        def _request(self, method, path, body=None):
            self.calls.append(path)
            if "page_size=10000" in path:
                return {"results": [{"id": 1}], "next": "https://api.example/x?page=2"}
            return {"results": [{"id": 2}], "next": None}

    api = PagedApi()
    assert api.list_channels() == [{"id": 1}, {"id": 2}]
    assert len(api.calls) == 2


def test_the_slate_stream_stays_last_after_the_fallbacks():
    api = api_with(
        [10, 11],
        [stream(10, "Tvg.us@SD", PRIMARY),
         stream(11, "Tvg.us@SD", "http://127.0.0.1:9721/slate.ts", "Could Not Dispatch")],
    )
    summary = MODULE.reconcile(api, entry(FALLBACK), max_streams=3)
    created_id = api.created[0]["id"]
    assert api.patched == {1: [10, created_id, 11]}
    assert summary["changed_channels"] == 1


def test_a_stale_primary_is_replaced_by_the_playlist_url():
    api = api_with([10], [stream(10, "Tvg.us@SD", "https://old.example/dead.m3u8")])
    summary = MODULE.reconcile(api, entry(FALLBACK))
    primary = api.created[0]
    assert primary["url"] == PRIMARY
    assert primary["name"] == "Channel"
    assert api.patched == {1: [primary["id"], api.created[1]["id"]]}
    assert summary["created_streams"] == 2
    assert summary["attached_streams"] == 2
    assert summary["changed_channels"] == 1


def test_a_missing_primary_is_created_before_the_fallbacks():
    api = api_with([11], [stream(11, "Tvg.us@SD", "http://127.0.0.1:9721/slate.ts",
                                "Could Not Dispatch")])
    MODULE.reconcile(api, entry(FALLBACK))
    assert [row["url"] for row in api.created] == [PRIMARY, FALLBACK]
    assert api.patched == {1: [api.created[0]["id"], api.created[1]["id"], 11]}


def test_load_channels_only_adds_a_no_fallback_channel(tmp_path, monkeypatch):
    monkeypatch.setattr(MODULE, "yaml", types.SimpleNamespace(safe_load=_playlist_loader))
    path = tmp_path / "a.yml"
    path.write_text("first", encoding="utf-8")
    channels = MODULE.load_channels([str(path)], only={"NoGuide.us@SD"})
    assert set(channels) == {"Tvg.us@SD", "NoGuide.us@SD"}
    assert channels["NoGuide.us@SD"]["url"] == "https://plain.example/live.m3u8"
    assert channels["NoGuide.us@SD"]["alt_urls"] == []
