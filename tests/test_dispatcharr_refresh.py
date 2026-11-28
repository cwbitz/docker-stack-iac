"""Coverage for the pure helpers in ``scripts/dispatcharr_refresh.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "dispatcharr_refresh.py"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: {}
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("dispatcharr_refresh", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def test_render_m3u_writes_the_extinf_attributes():
    text = MODULE.render_m3u([
        {"tvg_id": "Example.us@SD", "chno": 7, "logo": "https://img.example/x.png",
         "group": "Kids", "name": "Example (US)", "url": "https://cdn.example/live.m3u8"},
    ])
    assert text.splitlines()[0] == "#EXTM3U"
    assert 'tvg-id="Example.us@SD"' in text
    assert 'tvg-chno="7"' in text
    assert 'group-title="Kids"' in text
    assert text.splitlines()[2] == "https://cdn.example/live.m3u8"


def test_render_m3u_marks_a_resync_playlist():
    text = MODULE.render_m3u([{"tvg_id": "A.us@SD", "name": "A", "url": "u"}], "resync")
    assert text.splitlines()[1] == "# resync"


class FakeApi:
    def __init__(self, profiles):
        self.profiles = profiles
        self.calls = []

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/channels/profiles/":
            return {"results": list(self.profiles)}
        if method == "POST" and path == "/api/channels/profiles/":
            return {"id": 100 + len(self.calls), "name": body["name"]}
        return {}


def test_ensure_profiles_creates_missing_and_drops_undeclared_lineups():
    api = FakeApi([{"id": 1, "name": "iptv-org"}, {"id": 2, "name": "iptv-org.Old"}])
    ids = MODULE.ensure_profiles(api, "iptv-org", ["US", "UK"])
    assert set(ids) == {"iptv-org", "iptv-org.US", "iptv-org.UK"}
    assert ("DELETE", "/api/channels/profiles/2/", None) in api.calls
    assert ("POST", "/api/channels/profiles/", {"name": "iptv-org.US", "start_empty": True}) in api.calls


def test_ensure_profiles_keeps_the_base_and_existing_lineups():
    api = FakeApi([{"id": 1, "name": "iptv-org"}, {"id": 2, "name": "iptv-org.US"}])
    ids = MODULE.ensure_profiles(api, "iptv-org", ["US"])
    assert ids == {"iptv-org": 1, "iptv-org.US": 2}
    assert api.calls == [("GET", "/api/channels/profiles/", None)]


class StreamsApi(FakeApi):
    def __init__(self, streams):
        super().__init__([])
        self.streams = streams

    def list(self, path):
        assert path.startswith("/api/channels/streams/")
        return self.streams


def test_prune_excluded_streams_deletes_only_the_excluded_hosts():
    api = StreamsApi([
        {"id": 1, "url": "https://a.playouts.now.amagi.tv/playlist.m3u8"},
        {"id": 2, "url": "https://cdn.example/live.m3u8"},
    ])
    assert MODULE.prune_excluded_streams(api, ["playouts.now.amagi.tv"]) == 1
    assert ("DELETE", "/api/channels/streams/1/", None) in api.calls
    assert ("DELETE", "/api/channels/streams/2/", None) not in api.calls


def test_prune_excluded_streams_is_a_noop_without_hosts():
    api = StreamsApi([{"id": 1, "url": "https://a.example/live.m3u8"}])
    assert MODULE.prune_excluded_streams(api, []) == 0
    assert api.calls == []


def test_hls_parameters_insert_the_input_options_before_the_input():
    base = "ffmpeg -fflags +genpts -i {streamUrl} -map 0 -c copy"
    relaxed = MODULE.hls_parameters(base)
    assert "-extension_picky 0 -allowed_extensions ALL -i {streamUrl}" in relaxed
    assert MODULE.hls_parameters(relaxed) == relaxed


def test_is_hls_only_accepts_playlist_paths():
    assert MODULE.is_hls("https://cdn.example/a/index.m3u8?token=1")
    assert MODULE.is_hls("https://cdn.example/list.m3u")
    assert not MODULE.is_hls("http://192.0.2.1:8000/play/a08p")
    assert not MODULE.is_hls("")


class ProfileApi(FakeApi):
    def __init__(self, profiles):
        super().__init__(profiles)

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/core/streamprofiles/":
            return {"results": list(self.profiles)}
        if method == "POST" and path == "/api/core/streamprofiles/":
            return {"id": 200, "name": body["name"], "parameters": body["parameters"]}
        return {}


BASE_FFMPEG = "ffmpeg -fflags +genpts -i {streamUrl} -map 0 -c copy"


def test_ensure_hls_profile_copies_the_ffmpeg_profile_once():
    api = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG}])
    assert MODULE.ensure_hls_profile(api) == 200
    created = [call for call in api.calls if call[0] == "POST"][0][2]
    assert created["name"] == "FFmpeg (HLS)"
    assert created["command"] == "ffmpeg"
    assert "-extension_picky 0" in created["parameters"]

    relaxed = MODULE.hls_parameters(BASE_FFMPEG)
    again = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG},
                        {"id": 200, "name": "FFmpeg (HLS)", "parameters": relaxed}])
    assert MODULE.ensure_hls_profile(again) == 200
    assert again.calls == [("GET", "/api/core/streamprofiles/", None)]


def test_ensure_hls_profile_refreshes_a_stale_copy():
    api = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG},
                      {"id": 200, "name": "FFmpeg (HLS)", "parameters": "old"}])
    assert MODULE.ensure_hls_profile(api) == 200
    assert ("PATCH", "/api/core/streamprofiles/200/",
            {"parameters": MODULE.hls_parameters(BASE_FFMPEG)}) in api.calls


class AssignApi(FakeApi):
    def __init__(self, streams, channels):
        super().__init__([])
        self.streams = streams
        self.channels = channels

    def list(self, path):
        return self.streams if "streams" in path else self.channels


def test_assign_hls_profile_touches_only_all_hls_channels_on_a_relaxed_host():
    api = AssignApi(
        [{"id": 1, "url": "https://a.playouts.now.amagi.tv/x.m3u8"},
         {"id": 2, "url": "https://cdn.example/y.m3u8"},
         {"id": 3, "url": "http://192.0.2.1:8000/play/ts"}],
        [{"id": 10, "streams": [1, 2], "stream_profile_id": None},
         {"id": 11, "streams": [2], "stream_profile_id": None},
         {"id": 12, "streams": [1, 3], "stream_profile_id": None},
         {"id": 13, "streams": [2], "stream_profile_id": 200}])
    counts = MODULE.assign_hls_profile(api, 200, ["playouts.now.amagi.tv"])
    assert counts == {"assigned": 1, "cleared": 1}
    patches = {(call[1], tuple((call[2] or {}).items()))
               for call in api.calls if call[0] == "PATCH"}
    assert ("/api/channels/channels/10/", (("stream_profile_id", 200),)) in patches
    assert ("/api/channels/channels/13/", (("stream_profile_id", None),)) in patches
    assert len([call for call in api.calls if call[0] == "PATCH"]) == 2


def test_a_local_slate_does_not_disqualify_an_all_hls_chain():
    api = AssignApi(
        [{"id": 1, "url": "https://a.playouts.now.amagi.tv/x.m3u8"},
         {"id": 2, "url": "http://127.0.0.1:9721/slate.ts?channel=abc"}],
        [{"id": 20, "streams": [1, 2], "stream_profile_id": None}])
    assert MODULE.assign_hls_profile(api, 300, ["playouts.now.amagi.tv"]) == {
        "assigned": 1, "cleared": 0}


class ChannelListApi(FakeApi):
    def __init__(self, channels, enabled):
        super().__init__([])
        self.channels = channels
        self.enabled = set(enabled)

    def list(self, path):
        assert path.startswith("/api/channels/channels/")
        if "channel_profile_id=1" in path:
            return [channel for channel in self.channels if channel["id"] in self.enabled]
        return self.channels


def test_reconcile_base_profile_enables_declared_channels(monkeypatch, tmp_path):
    playlist = tmp_path / "playlist-full.yml"
    playlist.write_text("channels: []\n")
    monkeypatch.setattr(
        MODULE.yaml, "safe_load",
        lambda *args, **kwargs: {"channels": [{"tvg_id": "A"}, {"tvg_id": "B"}]})
    api = ChannelListApi([{"id": 1, "tvg_id": "A"}, {"id": 2, "tvg_id": "B"}], [1])
    assert MODULE.reconcile_base_profile(api, 1, str(playlist)) == 1
    assert ("PATCH", "/api/channels/profiles/1/channels/bulk-update/",
            {"channels": [{"channel_id": 2, "enabled": True}]}) in api.calls


def test_ensure_radio_profile_creates_the_synthetic_video_profile():
    api = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG}])
    assert MODULE.ensure_radio_profile(api) == 200
    created = [call for call in api.calls if call[0] == "POST"][0][2]
    assert created["name"] == "FFmpeg (Radio)"
    assert "-f lavfi -i color=" in created["parameters"]
    assert "-map 0:v -map 1:a" in created["parameters"]

    again = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG},
                       {"id": 200, "name": "FFmpeg (Radio)",
                        "parameters": MODULE.RADIO_PARAMETERS}])
    assert MODULE.ensure_radio_profile(again) == 200
    assert again.calls == [("GET", "/api/core/streamprofiles/", None)]


def test_assign_radio_profile_sets_the_declared_and_clears_the_rest():
    api = AssignApi([], [
        {"id": 10, "tvg_id": "2GB.au@SD", "stream_profile_id": None},
        {"id": 11, "tvg_id": "Old.au@SD", "stream_profile_id": 300},
        {"id": 12, "tvg_id": "Other.us@SD", "stream_profile_id": None},
    ])
    assert MODULE.assign_radio_profile(api, 300, ["2GB.au@SD"]) == {
        "assigned": 1, "cleared": 1}
    patches = {(call[1], tuple((call[2] or {}).items()))
               for call in api.calls if call[0] == "PATCH"}
    assert ("/api/channels/channels/10/", (("stream_profile_id", 300),)) in patches
    assert ("/api/channels/channels/11/", (("stream_profile_id", None),)) in patches
    assert len([call for call in api.calls if call[0] == "PATCH"]) == 2


class RepairApi(FakeApi):
    def __init__(self):
        super().__init__([])
        self.created = []

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/m3u/accounts/":
            return [{"id": 1}]
        if method == "GET" and path == "/api/m3u/accounts/1/":
            return {"channel_groups": [{"channel_group": "General",
                                        "enabled": True, "auto_channel_sync": True}]}
        if method == "POST" and path == "/api/channels/channels/from-stream/":
            self.created.append(body["stream_id"])
            return {"id": 99}
        return {}

    def list(self, path):
        if "channels/channels" in path:
            return [{"id": 10, "tvg_id": "Existing.us@SD"}]
        return [
            {"id": 1, "tvg_id": "Existing.us@SD", "channel_group": "General",
             "is_stale": False},
            {"id": 2, "tvg_id": "New.us@SD", "channel_group": "General",
             "is_stale": False},
        ]


def test_repair_channels_does_not_duplicate_an_existing_tvg_id():
    api = RepairApi()
    summary = MODULE.repair_channels(api, 1)
    assert api.created == [2]
    assert summary == {"orphans": 1, "created": 1}


class DedupeApi(FakeApi):
    def __init__(self):
        super().__init__([])
        self.deleted = []
        self.patched = []
        self.channels = [
            {"id": 1, "tvg_id": "A.us@SD", "auto_created": False},
            {"id": 2, "tvg_id": "A.us@SD", "auto_created": True},
            {"id": 3, "tvg_id": "A.us@SD", "auto_created": False},
            {"id": 4, "tvg_id": "B.us@SD", "auto_created": True},
            {"id": 5, "tvg_id": "Other.us@SD", "auto_created": True},
        ]
        self.streams = {1: [{"id": 10}], 2: [{"id": 10}, {"id": 11}],
                        3: [{"id": 12}], 4: [{"id": 13}], 5: [{"id": 14}]}

    def list(self, path):
        return self.channels

    def channel_streams(self, channel_id):
        return self.streams[channel_id]

    def set_channel_streams(self, channel_id, stream_ids):
        self.patched.append((channel_id, stream_ids))

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "DELETE":
            self.deleted.append(int(path.split("/")[4]))
        return None


def test_dedupe_channels_keeps_the_original_row_and_absorbs_its_streams(
        monkeypatch, tmp_path):
    monkeypatch.setattr(MODULE.yaml, "safe_load",
                        lambda *args, **kwargs: {"channels": [
                            {"tvg_id": "A.us@SD"}, {"tvg_id": "B.us@SD"}]})
    base = tmp_path / "playlist.yml"
    base.write_text("channels: []\n")
    api = DedupeApi()
    summary = MODULE.dedupe_channels(api, str(base))
    assert summary == {"removed": 1, "merged_streams": 1}
    assert api.patched == [(1, [10, 11])]
    assert api.deleted == [2]


class OrphanApi(FakeApi):
    def __init__(self):
        super().__init__([])
        self.deleted = []

    def list(self, path):
        assert "unassigned=1" in path
        return [{"id": 7}, {"id": 8}]

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "DELETE":
            self.deleted.append(int(path.split("/")[4]))
        return None


def test_prune_orphan_streams_deletes_every_unassigned_stream():
    api = OrphanApi()
    assert MODULE.prune_orphan_streams(api, 6) == 2
    assert api.deleted == [7, 8]


class NumberApi(FakeApi):
    def __init__(self):
        super().__init__([])
        self.bulk = []
        self.channels = [
            {"id": 3, "tvg_id": "C.us@SD", "channel_number": 9.0},
            {"id": 1, "tvg_id": "A.us@SD", "channel_number": 2.0},
            {"id": 2, "tvg_id": "B.us@SD", "channel_number": 1.0},
            {"id": 4, "tvg_id": "Other.us@SD", "channel_number": 4.0},
        ]

    def list(self, path):
        return self.channels

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/api/channels/channels/edit/bulk/":
            self.bulk.extend(body)
        return {}


def test_reconcile_channel_numbers_updates_the_rows_without_an_override(
        monkeypatch, tmp_path):
    monkeypatch.setattr(MODULE.yaml, "safe_load",
                        lambda *args, **kwargs: {"channels": [
                            {"tvg_id": "C.us@SD", "chno": 3},
                            {"tvg_id": "A.us@SD", "chno": 1},
                            {"tvg_id": "B.us@SD", "chno": 2}]})
    base = tmp_path / "playlist.yml"
    base.write_text("channels: []\n")
    api = NumberApi()
    assert MODULE.reconcile_channel_numbers(api, str(base)) == 3
    assert api.bulk[-3:] == [
        {"id": 1, "channel_number": 1.0},
        {"id": 2, "channel_number": 2.0},
        {"id": 3, "channel_number": 3.0},
    ]
    assert api.bulk[:3] == [
        {"id": 1, "channel_number": 10.0},
        {"id": 2, "channel_number": 11.0},
        {"id": 3, "channel_number": 12.0},
    ]


def test_xmltv_cache_complete_reads_the_tail(tmp_path):
    complete = tmp_path / "complete.xml"
    complete.write_bytes(b"<tv>" + b"x" * 20000 + b"</tv>\n")
    truncated = tmp_path / "truncated.xml"
    truncated.write_bytes(b"<tv>" + b"x" * 20000)
    assert MODULE.xmltv_cache_complete(str(complete))
    assert not MODULE.xmltv_cache_complete(str(truncated))
    assert not MODULE.xmltv_cache_complete(str(tmp_path / "missing.xml"))


class EpgApi:
    def __init__(self, sources, statuses=("success",)):
        self.sources = [dict(source) for source in sources]
        self.statuses = list(statuses)
        self.calls = []

    def list(self, path):
        assert path == "/api/epg/sources/"
        return [dict(source) for source in self.sources]

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/api/epg/sources/"):
            source_id = int(path.rstrip("/").split("/")[-1])
            row = next(s for s in self.sources if s["id"] == source_id)
            status = self.statuses.pop(0) if self.statuses else "success"
            return {**row, "status": status}
        return {}


def test_warm_epg_cache_skips_a_complete_cache(tmp_path, monkeypatch):
    cached = tmp_path / "1.xml"
    cached.write_bytes(b"<tv></tv>\n")
    api = EpgApi([{"id": 1, "name": "epg", "source_type": "xmltv",
                   "is_active": True, "file_path": str(cached)}])
    summary = MODULE.warm_epg_cache(api)
    assert summary["sources"] == 1
    assert summary["missing"] == []
    assert api.calls == []


def test_warm_epg_cache_forces_an_import_for_a_missing_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(MODULE.time, "sleep", lambda _seconds: None)
    api = EpgApi([{"id": 1, "name": "epg", "source_type": "xmltv",
                   "is_active": True, "file_path": str(tmp_path / "1.xml")}],
                 statuses=("error", "success"))
    summary = MODULE.warm_epg_cache(api)
    assert summary["missing"] == ["epg"]
    assert summary["warmed"] == ["epg"]
    assert ("POST", "/api/epg/import/", {"id": 1, "force": True}) in api.calls


def test_warm_epg_cache_awaits_a_running_download_instead_of_forcing(tmp_path, monkeypatch):
    monkeypatch.setattr(MODULE.time, "sleep", lambda _seconds: None)
    api = EpgApi([{"id": 1, "name": "epg", "source_type": "xmltv",
                   "is_active": True, "file_path": str(tmp_path / "1.xml")}],
                 statuses=("downloading", "success"))
    summary = MODULE.warm_epg_cache(api)
    assert summary["warmed"] == ["epg"]
    assert not any(call[0] == "POST" for call in api.calls)


def test_warm_epg_cache_records_a_failure_without_raising(tmp_path, monkeypatch):
    monkeypatch.setattr(MODULE.time, "sleep", lambda _seconds: None)
    api = EpgApi([{"id": 1, "name": "epg", "source_type": "xmltv",
                   "is_active": True, "file_path": str(tmp_path / "1.xml")}],
                 statuses=("error", "error"))
    summary = MODULE.warm_epg_cache(api)
    assert summary["warmed"] == []
    assert summary["failed"][0]["source"] == "epg"


def test_warm_epg_cache_ignores_non_xmltv_and_inactive_sources(tmp_path):
    api = EpgApi([
        {"id": 1, "name": "epg", "source_type": "xmltv", "is_active": False,
         "file_path": str(tmp_path / "1.xml")},
        {"id": 2, "name": "other", "source_type": "other", "is_active": True,
         "file_path": str(tmp_path / "2.xml")},
    ])
    summary = MODULE.warm_epg_cache(api)
    assert summary["sources"] == 2
    assert summary["missing"] == []
    assert api.calls == []

