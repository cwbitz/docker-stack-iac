"""Coverage for the profile choice in ``scripts/assign_stream_profiles.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "assign_stream_profiles.py"

# The script imports PyYAML for its config file; the profile choice under test
# does not need it, and the helper test environment only pins pytest.
sys.modules.setdefault("yaml", types.SimpleNamespace(safe_load=lambda *_: {}))


def _load():
    spec = importlib.util.spec_from_file_location("assign_stream_profiles", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def test_hls_chain_uses_streamlink():
    assert MODULE.channel_profile(["https://example.com/a.m3u8"], {}) == (
        "Streamlink", "streamlink")


def test_a_non_hls_alternate_forces_ffmpeg():
    assert MODULE.channel_profile(
        ["https://example.com/a.m3u8", "http://example.com/a.ts"], {}) == (
        "FFmpeg", "ffmpeg")


def test_headers_on_any_alternate_force_the_header_wrapper():
    headers = {"http://example.com/a.ts": {"referer": "https://example.com/"}}
    assert MODULE.channel_profile(
        ["https://example.com/a.m3u8", "http://example.com/a.ts"], headers) == (
        "FFmpeg (headers)", "ffmpeg-headers")


def test_hls_chain_with_headers_uses_streamlink_headers():
    headers = {"https://example.com/b.m3u8": {"referer": "https://example.com/"}}
    assert MODULE.channel_profile(
        ["https://example.com/a.m3u8", "https://example.com/b.m3u8"], headers) == (
        "Streamlink (headers)", "headers")


def test_youtube_only_uses_ytdlp():
    assert MODULE.channel_profile(["https://www.youtube.com/watch?v=abc"], {}) == (
        "yt-dlp", "ytdlp")


def test_youtube_is_ignored_when_an_hls_alternate_exists():
    assert MODULE.channel_profile(
        ["https://www.youtube.com/watch?v=abc", "https://example.com/a.m3u8"], {}) == (
        "Streamlink", "streamlink")


def test_slate_streams_are_identified():
    assert MODULE.is_slate("http://127.0.0.1:9721/slate.ts?channel=abc")
    assert not MODULE.is_slate("https://example.com/a.m3u8")
