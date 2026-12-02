"""Coverage for ``scripts/build_iptv_stream_health.py``; no network."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "scripts" / "build_iptv_stream_health.py")


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("build_iptv_stream_health", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def test_build_health_merges_and_dedupes():
    health = MODULE.build_health([
        {"country": "AD", "sources": 2, "generated_at": "2026-12-02T00:00:00+00:00",
         "dead_streams": [{"tvg_id": "A.ad@SD", "url": "https://a/1.m3u8",
                           "error": "manifest: HTTP 403"}]},
        {"country": "AE", "sources": 3, "generated_at": "2026-12-02T01:00:00+00:00",
         "dead_streams": [{"tvg_id": "A.ad@SD", "url": "https://a/1.m3u8",
                           "error": "manifest: HTTP 403"},
                          {"tvg_id": "B.ae@SD", "url": "https://b/2.m3u8",
                           "error": "segment: HTTP 404"}]},
    ])
    assert health["generated_at"] == "2026-12-02T01:00:00+00:00"
    assert health["probed"] == 5
    assert health["dead_streams"] == [
        {"tvg_id": "A.ad@SD", "url": "https://a/1.m3u8",
         "error": "manifest: HTTP 403", "checked_at": "2026-12-02T00:00:00+00:00"},
        {"tvg_id": "B.ae@SD", "url": "https://b/2.m3u8",
         "error": "segment: HTTP 404", "checked_at": "2026-12-02T01:00:00+00:00"},
    ]


def test_build_health_skips_youtube_urls():
    health = MODULE.build_health([
        {"country": "US", "sources": 1, "generated_at": "n",
         "dead_streams": [{"tvg_id": "Clip.us@SD",
                           "url": "https://www.youtube.com/watch?v=abc",
                           "error": "manifest: HTML body"}]},
    ])
    assert health["dead_streams"] == []
