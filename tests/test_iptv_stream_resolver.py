"""Coverage for the pure helpers in ``scripts/iptv_stream_resolver.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "scripts" / "iptv_stream_resolver.py")

stub = types.ModuleType("yaml")
stub.safe_load = lambda *args, **kwargs: {}
stub.YAMLError = Exception
sys.modules.setdefault("yaml", stub)


def load_module():
    spec = importlib.util.spec_from_file_location("iptv_stream_resolver", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()

CONFIG = {
    "proxy_base": "http://nginx-iptv",
    "mappings": [
        {
            "id": "example-us",
            "scheme": "https",
            "host": "cdn.example.com",
            "path": "/live/",
            "referer": "https://player.example.com/",
            "user_agent": "ExampleAgent",
            "cookie": "session=abc",
            "channels": ["Example.us@SD"],
        },
        {
            "id": "root-es",
            "scheme": "https",
            "host": "root.example.com:8443",
            "path": "/",
            "root_paths": ["/hls/"],
        },
        {
            "id": "proxy-ca",
            "scheme": "https",
            "host": "edge.example.com",
            "path": "/live/",
            "proxy": True,
            "user_agent": "ExampleAgent",
        },
        {
            "id": "redirect-us",
            "scheme": "https",
            "host": "short.example.com",
            "path": "/",
            "redirects": [{"from": "https://edge.example.com/live/", "to": "proxy-ca"}],
        },
        {
            "id": "sni-ca",
            "scheme": "https",
            "host": "sni.example.com",
            "path": "/",
            "sni": False,
        },
    ],
}


def test_resolve_mapping_reconstructs_the_upstream_url():
    mapping, upstream = MODULE.resolve_mapping(
        "http://nginx-iptv/example-us/index.m3u8?type=ae2", CONFIG)
    assert mapping["id"] == "example-us"
    assert upstream == "https://cdn.example.com/live/index.m3u8?type=ae2"


def test_resolve_mapping_handles_a_root_path():
    mapping, upstream = MODULE.resolve_mapping(
        "http://nginx-iptv/hls/channel/playlist.m3u8", CONFIG)
    assert mapping["id"] == "root-es"
    assert upstream == "https://root.example.com:8443/hls/channel/playlist.m3u8"


def test_resolve_mapping_leaves_a_direct_url_untouched():
    url = "https://origin.example.net/live.m3u8"
    mapping, upstream = MODULE.resolve_mapping(url, CONFIG)
    assert mapping is None
    assert upstream == url


def test_mapping_headers_are_optional():
    assert MODULE.mapping_headers(None) == {}
    assert MODULE.mapping_headers({"referer": "https://r/", "user_agent": "UA"}) == {
        "Referer": "https://r/", "User-Agent": "UA"}


def test_looks_like_manifest_only_accepts_manifest_extensions():
    assert MODULE.looks_like_manifest("https://cdn.example/live.m3u8")
    assert MODULE.looks_like_manifest("https://cdn.example/live.mpd?token=1")
    assert not MODULE.looks_like_manifest("https://cdn.example/playlist.php")
    assert not MODULE.looks_like_manifest("http://origin:8001/1:0:1:0:0:0:0:0:0:")


def test_output_args_default_to_a_remux():
    args = MODULE.output_args()
    assert "-c" in args and "copy" in args
    assert "-f" in args and "mpegts" in args
    assert "h264_nvenc" not in args


def test_output_args_transcode_use_nvenc(monkeypatch):
    monkeypatch.setattr(MODULE, "TRANSCODE", True)
    args = MODULE.output_args()
    assert "h264_nvenc" in args
    assert "aac" in args


def test_ffmpeg_headers_uses_crlf():
    assert MODULE.ffmpeg_headers({}) == []
    headers = MODULE.ffmpeg_headers({"Referer": "https://r/", "User-Agent": "UA"})
    assert headers[0] == "-headers"
    assert headers[1] == "Referer: https://r/\r\nUser-Agent: UA\r\n"


def test_prepare_fetches_a_normal_mapping_directly(monkeypatch):
    monkeypatch.setattr(MODULE, "load_config", lambda: CONFIG)
    fetch, headers = MODULE.prepare("http://nginx-iptv/example-us/index.m3u8")
    assert fetch == "https://cdn.example.com/live/index.m3u8"
    assert headers["Referer"] == "https://player.example.com/"


def test_prepare_passes_a_proxy_mapping_through(monkeypatch):
    monkeypatch.setattr(MODULE, "load_config", lambda: CONFIG)
    url = "http://nginx-iptv/proxy-ca/index.m3u8"
    assert MODULE.prepare(url) == (url, {})


def test_prepare_passes_a_redirect_to_a_proxy_mapping_through(monkeypatch):
    monkeypatch.setattr(MODULE, "load_config", lambda: CONFIG)
    url = "http://nginx-iptv/redirect-us/index.m3u8"
    assert MODULE.prepare(url) == (url, {})


def test_prepare_fetches_a_direct_url_unchanged(monkeypatch):
    monkeypatch.setattr(MODULE, "load_config", lambda: CONFIG)
    url = "https://origin.example.net/live.m3u8"
    assert MODULE.prepare(url) == (url, {})


def test_prepare_passes_an_sni_off_mapping_through(monkeypatch):
    monkeypatch.setattr(MODULE, "load_config", lambda: CONFIG)
    url = "http://nginx-iptv/sni-ca/index.m3u8"
    assert MODULE.prepare(url) == (url, {})


def test_streamlink_argv_caps_the_variant():
    argv = MODULE.streamlink_argv(None, "--stream-url", "u", "best")
    assert "--stream-sorting-excludes" in argv
    assert ">1080p" in argv


def test_streamlink_argv_sets_the_hls_live_edge():
    argv = MODULE.streamlink_argv(None, "--stdout", "u", "best", hls=True)
    assert "--hls-live-edge" in argv
    assert "1" in argv
    assert "--hls-segment-stream-data" in argv
    plain = MODULE.streamlink_argv(None, "--stdout", "u", "best")
    assert "--hls-live-edge" not in plain





def test_the_direct_ffmpeg_input_relaxes_the_extension_check(monkeypatch):
    monkeypatch.setattr(MODULE, "streamlink_url", lambda url, config: None)
    command = MODULE.build("https://cdn.example/tokenized.m3u8", {})
    assert "-extension_picky 0 -allowed_extensions ALL" in command


def test_the_audio_language_is_selected_on_the_playback_command(monkeypatch):
    monkeypatch.setattr(MODULE, "streamlink_url", lambda url, config: url)
    command = MODULE.build("https://cdn.example/live.m3u8", {},
                           language="eng")
    assert "--hls-audio-select eng" in command
    plain = MODULE.build("https://cdn.example/live.m3u8", {})
    assert "--hls-audio-select" not in plain


def test_audio_language_reads_the_generated_map(tmp_path, monkeypatch):
    path = tmp_path / "languages.yml"
    path.write_text("Cinecanal.us@Panregional: eng\n", encoding="utf-8")
    monkeypatch.setattr(MODULE, "LANGUAGES_PATH", str(path))
    monkeypatch.setattr(MODULE, "_LANGUAGES", None)
    monkeypatch.setattr(MODULE.yaml, "safe_load",
                        lambda handle: {"Cinecanal.us@Panregional": "eng"})
    assert MODULE.audio_language("Cinecanal.us@Panregional") == "eng"
    assert MODULE.audio_language("Unknown.us@SD") == ""
    assert MODULE.audio_language("") == ""
