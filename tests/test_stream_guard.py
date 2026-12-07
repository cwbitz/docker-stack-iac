"""Coverage for ``scripts/stream_guard.py``; no network."""
from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "stream_guard.py"


def _load():
    spec = importlib.util.spec_from_file_location("stream_guard", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def packet(pid: int, payload: bytes, start: bool = False) -> bytes:
    header = bytes([
        0x47,
        (0x40 if start else 0x00) | ((pid >> 8) & 0x1F),
        pid & 0xFF,
        0x10,
    ])
    return header + payload + b"\xff" * (MODULE.PACKET - len(header) - len(payload))


def section(table: int, body: bytes) -> bytes:
    length = len(body) + 4
    head = bytes([table, (0xB0 | (length >> 8)), length & 0xFF]) + body
    return head + b"\x00\x00\x00\x00"


def pat(pmt_pid: int = 0x1000) -> bytes:
    body = bytes([0x00, 0x01, 0xC1, 0x00, 0x00])
    body += bytes([0x00, 0x01, 0xE0 | (pmt_pid >> 8), pmt_pid & 0xFF])
    return packet(0, b"\x00" + section(0x00, body), start=True)


def pmt(streams) -> bytes:
    body = bytes([0x00, 0x01, 0xC1, 0x00, 0x00,
                  0xE0 | (0x0100 >> 8), 0x00, 0xF0, 0x00])
    for kind, pid in streams:
        body += bytes([kind, 0xE0 | (pid >> 8), pid & 0xFF, 0xF0, 0x00])
    return packet(0x1000, b"\x00" + section(0x02, body), start=True)


def pes(pid: int) -> bytes:
    return packet(pid, b"\x00\x00\x01\xe0\x00\x00\x80\x80\x05\x21\x00\x01\x00\x01", start=True)


def stream(*, video=True, audio=True) -> bytes:
    streams = ([(0x1B, 0x0100)] if video else []) + ([(0x0F, 0x0101)] if audio else [])
    data = pat() + pmt(streams)
    if video:
        data += pes(0x0100)
    if audio:
        data += pes(0x0101)
    return data


def test_detects_video_and_audio():
    watch = MODULE.MediaWatch()
    watch.feed(stream())
    assert watch.ready


def test_audio_only_radio_is_ready():
    watch = MODULE.MediaWatch()
    watch.feed(stream(video=False))
    assert not watch.video
    assert watch.audio
    assert watch.ready


def test_video_only_is_ready():
    watch = MODULE.MediaWatch()
    watch.feed(stream(audio=False))
    assert watch.video
    assert not watch.audio
    assert watch.ready


def test_no_media_is_not_ready():
    watch = MODULE.MediaWatch()
    watch.feed(stream(video=False, audio=False))
    assert not watch.video
    assert not watch.audio
    assert not watch.ready


def test_split_packets_are_reassembled():
    watch = MODULE.MediaWatch()
    data = stream()
    for index in range(0, len(data), 41):
        watch.feed(data[index:index + 41])
    assert watch.ready


def test_slate_urls_bypass_the_gate():
    assert MODULE.is_slate("http://127.0.0.1:9721/slate.ts?channel=abc")
    assert not MODULE.is_slate("https://example.com/live.m3u8")


def test_arcvideo_protected_is_rejected():
    watch = MODULE.MediaWatch()
    watch.feed(b"ARCVIDEO-PROTECTED0\xbc\x00\x06\x84\x80")
    assert watch.invalid
    assert not watch.ready


def test_arcvideo_signature_split_across_chunks_is_detected():
    watch = MODULE.MediaWatch()
    watch.feed(b"ARCVID")
    assert not watch.invalid
    watch.feed(b"EO-PROTECTED0\xbc")
    assert watch.invalid


def test_delegates_match_the_panel_profiles():
    args = MODULE.argparse.Namespace(delegate="streamlink", insecure=False,
                                     user_agent="UA", map="")
    command = MODULE.command(args, "https://example.com/live.m3u8")
    assert command[0] == "streamlink"
    assert "--ffmpeg-fout" in command and command[-2:] == ["https://example.com/live.m3u8", "best"]
    args = MODULE.argparse.Namespace(delegate="ffmpeg", insecure=False,
                                     user_agent="UA", map="")
    command = MODULE.command(args, "https://example.com/live.ts")
    assert command[0] == "ffmpeg"
    assert command[-3:] == ["-f", "mpegts", "pipe:1"]
    args = MODULE.argparse.Namespace(delegate="ffmpeg-loop", insecure=False,
                                     user_agent="UA", map="")
    command = MODULE.command(args, "https://example.com/vod.m3u8")
    assert command[0] == "ffmpeg"
    assert "-stream_loop" not in command


def test_ffmpeg_headers_reads_the_map(tmp_path):
    headers = tmp_path / "headers.json"
    headers.write_text(
        '{"https://example.com/live.ts": '
        '{"url": "http://nginx-iptv/example/live.ts", '
        '"referer": "https://example.com/", "user_agent": "Agent/1"}}',
        encoding="utf-8")
    args = MODULE.argparse.Namespace(delegate="ffmpeg-headers", insecure=False,
                                     user_agent="UA", map=str(headers))
    command = MODULE.command(args, "https://example.com/live.ts")
    assert command[0] == "ffmpeg"
    assert "http://nginx-iptv/example/live.ts" in command
    assert "-headers" in command
    assert "Referer: https://example.com/\r\n" in command
    index = command.index("-user_agent")
    assert command[index + 1] == "Agent/1"


def box(kind: bytes, payload: bytes) -> bytes:
    return (len(payload) + 8).to_bytes(4, "big") + kind + payload


def fmp4(*, video=True, audio=True, media=True) -> bytes:
    tracks = b""
    if video:
        handler = box(b"hdlr", b"\x00" * 8 + b"vide" + b"\x00" * 12)
        tracks += box(b"trak", box(b"mdia", handler))
    if audio:
        handler = box(b"hdlr", b"\x00" * 8 + b"soun" + b"\x00" * 12)
        tracks += box(b"trak", box(b"mdia", handler))
    data = box(b"ftyp", b"isom\x00\x00\x02\x00isomiso2avc1mp41")
    data += box(b"moov", tracks)
    if media:
        data += box(b"moof", b"\x00" * 16) + box(b"mdat", b"\x00" * 32)
    return data


def test_fmp4_video_only_is_ready():
    watch = MODULE.MediaWatch()
    watch.feed(fmp4(video=True, audio=False))
    assert watch.video and not watch.audio
    assert watch.ready


def test_fmp4_audio_only_is_ready():
    watch = MODULE.MediaWatch()
    watch.feed(fmp4(video=False, audio=True))
    assert watch.audio and not watch.video
    assert watch.ready


def test_fmp4_init_segment_is_not_ready():
    watch = MODULE.MediaWatch()
    watch.feed(fmp4(media=False))
    assert watch.video and watch.audio
    assert not watch.payload
    assert not watch.ready


def test_fmp4_split_chunks_are_reassembled():
    watch = MODULE.MediaWatch()
    data = fmp4()
    for index in range(0, len(data), 7):
        watch.feed(data[index:index + 7])
    assert watch.ready
