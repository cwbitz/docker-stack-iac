"""Coverage for ``scripts/audit_iptv_streams.py``; no test touches the network."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "audit_iptv_streams.py"
NOW = "2026-12-01T00:00:00+00:00"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("audit_iptv_streams", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()

MAPPINGS = [
    {"id": "host", "prefix": "https://example.com/", "sni": True, "proxy": False,
     "referer": "https://example.com/", "user_agent": "", "cookie": ""},
    {"id": "live", "prefix": "https://example.com/live/", "sni": True,
     "proxy": False, "referer": "https://player.example.com/",
     "user_agent": "Probe/1.0", "cookie": "session=1"},
    {"id": "no-sni", "prefix": "https://edge.example.net/out/", "sni": False,
     "proxy": False, "referer": "", "user_agent": "Edge/1.0", "cookie": ""},
    {"id": "behind", "prefix": "https://behind.example.org/", "sni": True,
     "proxy": True, "referer": "https://behind.example.org/",
     "user_agent": "", "cookie": ""},
]


def result(**overrides):
    base = {"status": 200, "body": b"#EXTM3U\n#EXT-X-TARGETDURATION:2\n",
            "content_type": "application/vnd.apple.mpegurl", "error": ""}
    base.update(overrides)
    return base


def test_the_longest_prefix_selects_the_referer_headers():
    mapping = MODULE.match_mapping("https://example.com/live/ch.m3u8", MAPPINGS)
    assert mapping["id"] == "live"
    assert MODULE.request_headers(mapping) == {
        "Referer": "https://player.example.com/",
        "User-Agent": "Probe/1.0",
        "Cookie": "session=1",
    }
    assert MODULE.match_mapping("https://example.com/other.m3u8", MAPPINGS)["id"] == "host"
    assert MODULE.request_headers(
        MODULE.match_mapping("https://example.com/other.m3u8", MAPPINGS)) == {
        "Referer": "https://example.com/"}
    assert MODULE.match_mapping("https://unmapped.example/x.m3u8", MAPPINGS) is None
    assert MODULE.request_headers(None) == {}


def test_an_empty_prefix_never_matches():
    assert MODULE.match_mapping("https://example.com/live/ch.m3u8",
                                [{"id": "all", "prefix": ""}]) is None


def test_the_probe_uses_the_matching_headers_and_the_mapping_tls_mode(monkeypatch):
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append((url, kwargs))
        return result()

    monkeypatch.setattr(MODULE, "fetch", fake_fetch)
    referer_map = {"mappings": MAPPINGS}
    assert MODULE.probe("https://example.com/live/ch.m3u8", referer_map) == ""
    assert MODULE.probe("https://example.com/other.m3u8", referer_map) == ""
    assert MODULE.probe("https://unmapped.example/x.m3u8", referer_map) == ""
    assert MODULE.probe("https://edge.example.net/out/ch.m3u8", referer_map) == ""
    assert MODULE.probe("https://behind.example.org/stream.m3u8", referer_map) == ""

    live, plain, unmapped, no_sni, behind = (call[1] for call in calls)
    assert live["headers"]["User-Agent"] == "Probe/1.0"
    assert live["sni"] is True and live["insecure"] is False
    assert plain["headers"] == {"Referer": "https://example.com/"}
    assert unmapped["headers"] == {}
    assert no_sni["headers"] == {"User-Agent": "Edge/1.0"}
    assert no_sni["sni"] is False and no_sni["insecure"] is True
    assert behind["sni"] is True and behind["insecure"] is True


def test_an_unmapped_url_can_still_skip_certificate_checks(monkeypatch):
    calls = []

    def fake_fetch(url, **kwargs):
        calls.append(kwargs)
        return result()

    monkeypatch.setattr(MODULE, "fetch", fake_fetch)
    MODULE.probe("https://unmapped.example/x.m3u8", {"mappings": MAPPINGS},
                 insecure=True)
    assert calls[0]["insecure"] is True


def test_health_classification():
    assert MODULE.classify(result()) == ""
    assert MODULE.classify(result(
        body=b'<?xml version="1.0"?><MPD xmlns="urn:mpeg:dash:schema:mpd:2011"/>',
        content_type="application/dash+xml")) == ""
    assert MODULE.classify(result(body=b"\x47\x40\x11\x10",
                                  content_type="video/mp2t")) == ""
    assert MODULE.classify(result(body=b"   \n")) == "empty body"
    assert MODULE.classify(result(body=b"", content_type="")) == "empty body"
    assert MODULE.classify(result(
        body=b"<!DOCTYPE html><html><body>blocked</body></html>",
        content_type="text/html")) == \
        "HTML body where a manifest/media was expected"
    assert MODULE.classify(result(
        body=b"<html><body>blocked</body></html>", content_type="")) == \
        "HTML body where a manifest/media was expected"
    assert MODULE.classify(result(status=404, body=b"gone",
                                  content_type="text/plain")) == "HTTP 404"
    assert MODULE.classify(result(status=503, body=b"", content_type="")) == "HTTP 503"
    assert MODULE.classify(result(status=204, body=b"", content_type="")) == "empty body"


def test_transport_failures_are_dead_with_their_reason():
    assert MODULE.classify({"status": None, "body": b"", "content_type": "",
                            "error": "timeout after 8s"}) == "timeout after 8s"
    assert MODULE.classify({"status": None, "body": b"", "content_type": "",
                            "error": "TLS error: certificate verify failed"}) == \
        "TLS error: certificate verify failed"
    assert MODULE.classify({"status": None, "body": b"", "content_type": "",
                            "error": ""}) == "no HTTP response"
    assert MODULE.classify({"status": None, "body": b"", "content_type": "",
                            "error": "empty reply"}) == "empty reply"


def test_stream_targets_use_the_primary_url_unless_every_stream_is_asked():
    entries = [
        {"tvg_id": "A.us@SD", "streams": [
            {"url": "https://cdn.example/low.m3u8", "quality": "480p"},
            {"url": "https://cdn.example/high.m3u8", "quality": "1080p"}]},
        {"tvg_id": "B.us@SD", "url": "https://cdn.example/b.m3u8",
         "alt_urls": ["https://cdn.example/b-backup.m3u8"]},
        {"tvg_id": "C.us@SD", "streams": [
            {"url": "https://cdn.example/c.m3u8", "quality": None}]},
    ]
    assert MODULE.stream_targets(entries) == [
        ("A.us@SD", "https://cdn.example/high.m3u8"),
        ("B.us@SD", "https://cdn.example/b.m3u8"),
        ("C.us@SD", "https://cdn.example/c.m3u8"),
    ]
    assert MODULE.stream_targets(entries, all_streams=True) == [
        ("A.us@SD", "https://cdn.example/low.m3u8"),
        ("A.us@SD", "https://cdn.example/high.m3u8"),
        ("B.us@SD", "https://cdn.example/b.m3u8"),
        ("B.us@SD", "https://cdn.example/b-backup.m3u8"),
        ("C.us@SD", "https://cdn.example/c.m3u8"),
    ]


def test_a_channel_without_an_id_or_stream_is_skipped():
    entries = [{"name": "no id", "url": "https://cdn.example/a.m3u8"},
               {"tvg_id": "B.us@SD", "streams": []},
               {"tvg_id": "C.us@SD", "url": "rtmp://cdn.example/live"}]
    assert MODULE.stream_targets(entries) == []


def test_probe_urls_probes_each_url_once_and_reports_the_dead(monkeypatch):
    def fake_probe(url, referer_map=None, timeout=None, insecure=False,
                   max_bytes=None):
        reason = "" if url.endswith("live.m3u8") else "manifest: HTTP 403"
        return {"reason": reason, "audio": []}

    monkeypatch.setattr(MODULE, "probe_stream_info", fake_probe)
    results = MODULE.probe_urls([
        "https://a.example/live.m3u8",
        "https://a.example/gone.m3u8",
        "https://a.example/live.m3u8",
    ], {}, workers=2, timeout=1, max_seconds=5)
    assert results == {"https://a.example/live.m3u8": "",
                       "https://a.example/gone.m3u8": "manifest: HTTP 403"}


def test_probe_urls_without_targets_does_nothing(monkeypatch):
    monkeypatch.setattr(MODULE, "probe_stream_info",
                        lambda *args, **kwargs: {"reason": "unexpected", "audio": []})
    assert MODULE.probe_urls([], {}) == {}


def test_dead_rows_carry_the_channel_and_the_evidence():
    results = {"https://a.example/gone.m3u8": "HTTP 403",
               "https://a.example/live.m3u8": ""}
    rows = MODULE.dead_rows([
        ("A.us@SD", "https://a.example/gone.m3u8"),
        ("B.us@SD", "https://a.example/live.m3u8"),
    ], results, NOW)
    assert rows == [{"tvg_id": "A.us@SD", "url": "https://a.example/gone.m3u8",
                     "error": "HTTP 403", "checked_at": NOW}]


def test_write_report_marks_the_generated_file(tmp_path):
    path = tmp_path / "provider" / "stream-health.yml"
    MODULE.write_report(str(path), {"generated_at": NOW, "dead_streams": []})
    assert path.read_text(encoding="utf-8").startswith(
        "# Generated by audit_iptv_streams.py")


MASTER = b"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlive/index.m3u8\n"
MEDIA = b"#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXTINF:4,\nseg1.ts\n"


def test_next_manifest_url_resolves_the_first_child():
    assert MODULE.next_manifest_url(MASTER, "https://a.example/master.m3u8") == \
        "https://a.example/live/index.m3u8"
    assert MODULE.next_manifest_url(MEDIA, "https://a.example/live/index.m3u8") == \
        "https://a.example/live/seg1.ts"
    assert MODULE.next_manifest_url(b"not a playlist", "https://a.example/") == ""


def test_probe_stream_reaches_the_segment(monkeypatch):
    replies = {
        "https://a.example/master.m3u8": result(body=MASTER),
        "https://a.example/live/index.m3u8": result(body=MEDIA),
        "https://a.example/live/seg1.ts": result(body=b"\x47" * 1024),
    }
    monkeypatch.setattr(MODULE, "fetch", lambda url, **kwargs: replies[url])
    assert MODULE.probe_stream("https://a.example/master.m3u8") == ""


def test_probe_stream_names_the_failing_layer(monkeypatch):
    replies = {
        "https://a.example/master.m3u8": result(body=MASTER),
        "https://a.example/live/index.m3u8": result(status=404, body=b"gone"),
        "https://a.example/media.m3u8": result(body=MEDIA),
        "https://a.example/seg1.ts": result(body=b""),
    }
    monkeypatch.setattr(MODULE, "fetch", lambda url, **kwargs: replies[url])
    assert MODULE.probe_stream("https://a.example/master.m3u8") == "variant: HTTP 404"
    assert MODULE.probe_stream("https://a.example/media.m3u8") == "segment: empty body"


def test_manifest_children_prefers_a_variant_over_a_media_rendition():
    body = (b'#EXTM3U\n'
            b'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="audio",LANGUAGE="en",'
            b'URI="audio/eng/audio.m3u8?jwt=abc"\n'
            b'#EXT-X-STREAM-INF:BANDWIDTH=1,AUDIO="audio"\n'
            b'1042180/playlist.m3u8?jwt=abc\n')
    children = MODULE.manifest_children(body, "https://cdn.example/master.m3u8")
    assert children[0] == "https://cdn.example/1042180/playlist.m3u8?jwt=abc"


def test_manifest_children_skips_unusable_lines():
    body = (b"#EXTM3U\n#EXT-X-TARGETDURATION:6\nEXT-X-VERSION:5\n"
            b"https://cdn.example/seg 1.ts\nhttps://cdn.example/seg1.ts\n")
    children = MODULE.manifest_children(body, "https://cdn.example/live.m3u8")
    assert children == ["https://cdn.example/seg1.ts"]


def test_youtube_watch_pages_are_healthy_for_ytdlp():
    assert MODULE.is_ytdlp("https://www.youtube.com/watch?v=abc")
    assert MODULE.is_ytdlp("https://youtu.be/abc")
    assert not MODULE.is_ytdlp("https://cdn.example/live.m3u8")
    assert MODULE.probe_stream_info("https://www.youtube.com/watch?v=abc") == {
        "reason": "", "audio": []}
