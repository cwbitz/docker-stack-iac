"""Coverage for the pure helpers in ``scripts/dispatcharr_refresh.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

import pytest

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


def test_primary_stream_url_uses_the_playlist_selection():
    entry = {"streams": [
        {"url": "https://cdn.example/low.m3u8", "quality": "480p"},
        {"url": "https://cdn.example/high.m3u8", "quality": "1080p"}]}
    assert MODULE.primary_stream_url(entry) == "https://cdn.example/high.m3u8"
    assert MODULE.primary_stream_url({"streams": []}) == ""


def test_is_youtube_accepts_only_the_youtube_hosts():
    assert MODULE.is_youtube("https://www.youtube.com/channel/UC/live")
    assert MODULE.is_youtube("https://youtu.be/abc")
    assert MODULE.is_youtube("https://www.youtube-nocookie.com/embed/abc")
    assert not MODULE.is_youtube("https://cdn.example/live.m3u8")
    assert not MODULE.is_youtube("https://notyoutube.com/live")
    assert not MODULE.is_youtube("")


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


def test_ensure_ytdlp_profile_creates_the_command_once():
    api = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG}])
    assert MODULE.ensure_ytdlp_profile(api) == 200
    created = [call for call in api.calls if call[0] == "POST"][0][2]
    assert created["name"] == "yt-dlp"
    assert created["command"] == "yt-dlp"
    assert created["parameters"] == MODULE.YTDLP_PARAMETERS

    again = ProfileApi([{"id": 200, "name": "yt-dlp",
                         "parameters": MODULE.YTDLP_PARAMETERS}])
    assert MODULE.ensure_ytdlp_profile(again) == 200
    assert again.calls == [("GET", "/api/core/streamprofiles/", None)]


def test_ensure_ytdlp_profile_refreshes_a_stale_copy():
    api = ProfileApi([{"id": 200, "name": "yt-dlp", "parameters": "old"}])
    assert MODULE.ensure_ytdlp_profile(api) == 200
    assert ("PATCH", "/api/core/streamprofiles/200/",
            {"parameters": MODULE.YTDLP_PARAMETERS}) in api.calls


class AssignApi(FakeApi):
    def __init__(self, streams, channels):
        super().__init__([])
        self.streams = streams
        self.channels = channels

    def list(self, path):
        return self.streams if "streams" in path else self.channels


def test_assign_stream_profiles_gives_each_channel_one_profile():
    api = AssignApi(
        [{"id": 1, "url": "https://www.youtube.com/channel/UC/live"},
         {"id": 2, "url": "https://cdn.example/live.m3u8"},
         {"id": 3, "url": "http://127.0.0.1:9721/slate.ts?channel=abc"},
         {"id": 4, "url": "https://cdn.example/audio.mp3"},
         {"id": 5, "url": "https://cdn.example/other.m3u8"}],
        [{"id": 10, "tvg_id": "Radio.au@SD", "streams": [4], "stream_profile_id": None},
         {"id": 11, "tvg_id": "Clip.us@SD", "streams": [1, 3], "stream_profile_id": None},
         {"id": 12, "tvg_id": "Wrap.de@SD", "streams": [2], "stream_profile_id": 9},
         {"id": 13, "tvg_id": "Mixed.us@SD", "streams": [1, 2], "stream_profile_id": None},
         {"id": 14, "tvg_id": "Gone.us@SD", "streams": [5], "stream_profile_id": 9}])
    assert MODULE.assign_stream_profiles(
        api, 9, 200, 300,
        ["Radio.au@SD", "Wrap.de@SD", "Mixed.us@SD"],
        ["youtube.com"], ["Radio.au@SD"]) == {
        "resolver": 1, "ytdlp": 1, "radio": 1, "cleared": 1}
    patches = {(call[1], tuple((call[2] or {}).items()))
               for call in api.calls if call[0] == "PATCH"}
    assert patches == {
        ("/api/channels/channels/10/", (("stream_profile_id", 300),)),
        ("/api/channels/channels/11/", (("stream_profile_id", 200),)),
        ("/api/channels/channels/13/", (("stream_profile_id", 9),)),
        ("/api/channels/channels/14/", (("stream_profile_id", None),)),
    }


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
    playlist = tmp_path / "playlist-00.yml"
    playlist.write_text("channels: []\n")
    monkeypatch.setattr(
        MODULE.yaml, "safe_load",
        lambda *args, **kwargs: {"channels": [{"tvg_id": "A"}, {"tvg_id": "B"}]})
    api = ChannelListApi([{"id": 1, "tvg_id": "A"}, {"id": 2, "tvg_id": "B"}], [1])
    assert MODULE.reconcile_base_profile(api, 1, str(playlist)) == 1
    assert ("PATCH", "/api/channels/profiles/1/channels/bulk-update/",
            {"channels": [{"channel_id": 2, "enabled": True}]}) in api.calls


def test_reconcile_base_profile_disables_channels_that_left_the_playlist(monkeypatch, tmp_path):
    playlist = tmp_path / "playlist-00.yml"
    playlist.write_text("channels: []\n")
    monkeypatch.setattr(
        MODULE.yaml, "safe_load",
        lambda *args, **kwargs: {"channels": [{"tvg_id": "A"}]})
    api = ChannelListApi([{"id": 1, "tvg_id": "A"}, {"id": 2, "tvg_id": "B"}], [1, 2])
    assert MODULE.reconcile_base_profile(api, 1, str(playlist)) == 1
    assert ("PATCH", "/api/channels/profiles/1/channels/bulk-update/",
            {"channels": [{"channel_id": 2, "enabled": False}]}) in api.calls


def test_ensure_radio_profile_creates_the_wrapper_radio_profile():
    api = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG}])
    assert MODULE.ensure_radio_profile(api) == 200
    created = [call for call in api.calls if call[0] == "POST"][0][2]
    assert created["name"] == "FFmpeg (Radio)"
    assert created["command"] == "python3"
    assert "iptv_stream_resolver.py --radio" in created["parameters"]
    assert "{streamUrl}" in created["parameters"]

    again = ProfileApi([{"id": 1, "name": "FFmpeg", "parameters": BASE_FFMPEG},
                       {"id": 200, "name": "FFmpeg (Radio)",
                        "command": MODULE.RADIO_COMMAND,
                        "parameters": MODULE.RADIO_PARAMETERS}])
    assert MODULE.ensure_radio_profile(again) == 200
    assert again.calls == [("GET", "/api/core/streamprofiles/", None)]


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



def test_proxy_channel_ids_marks_only_proxied_channels():
    entries = [
        {"tvg_id": "A.us@SD",
         "streams": [{"url": "https://cdn.example/live/master.m3u8"}]},
        {"tvg_id": "B.us@SD",
         "streams": [{"url": "https://other.example/live.m3u8"}]},
    ]
    referer_map = {
        "proxy_base": "http://nginx-iptv",
        "mappings": [{"id": "cdn-example", "prefix": "https://cdn.example/"}],
    }
    assert MODULE.proxy_channel_ids(entries, referer_map) == {"A.us@SD"}
    assert MODULE.proxy_channel_ids(entries, {}) == set()


def test_ensure_resolver_profile_creates_the_python_profile():
    api = ProfileApi([])
    assert MODULE.ensure_resolver_profile(api) == 200
    created = [call for call in api.calls if call[0] == "POST"][0][2]
    assert created["name"] == "IPTV Resolver"
    assert created["command"] == "python3"
    assert created["parameters"].endswith("--tvg-id {tvgId} {streamUrl}")


class ProfileChannelsApi(AssignApi):
    def __init__(self, profiles, channels):
        super().__init__([], channels)
        self.profiles = profiles

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/core/streamprofiles/":
            return {"results": list(self.profiles)}
        return {}


def test_prune_stream_profiles_deletes_only_unreferenced_legacy_names():
    api = ProfileChannelsApi([{"id": 9, "name": "IPTV Wrapper"},
                              {"id": 10, "name": "IPTV Resolver"}],
                             [{"id": 1, "stream_profile_id": 10}])
    assert MODULE.prune_stream_profiles(api, ("IPTV Wrapper",)) == ["IPTV Wrapper"]
    assert ("DELETE", "/api/core/streamprofiles/9/", None) in api.calls
    api2 = ProfileChannelsApi([{"id": 9, "name": "IPTV Wrapper"}],
                              [{"id": 1, "stream_profile_id": 9}])
    assert MODULE.prune_stream_profiles(api2, ("IPTV Wrapper",)) == []
    assert not [call for call in api2.calls if call[0] == "DELETE"]


def test_ensure_resolver_profile_refreshes_an_existing_copy():
    api = ProfileApi([{"id": 9, "name": "IPTV Resolver", "parameters": "old"}])
    assert MODULE.ensure_resolver_profile(api) == 9
    assert api.calls[-1][0] == "PATCH"


def test_main_rejects_an_out_dir_inside_the_config_tree(tmp_path):
    config = tmp_path / "config"
    for out_dir in (config, config / "generated"):
        with pytest.raises(SystemExit):
            MODULE.main(["--config", str(config), "--out-dir", str(out_dir),
                         "--api-url", "http://127.0.0.1",
                         "--api-key-file", str(tmp_path / "api.key")])
