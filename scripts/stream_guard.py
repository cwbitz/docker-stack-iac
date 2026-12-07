#!/usr/bin/env python3
"""Relay a live stream and fail over when it never produces decodable media.

Dispatcharr starts a stream process and waits for bytes. A source that accepts
the connection but sends no video, no audio, or a stalled manifest keeps the
proxy buffering forever, so the channel never reaches its fallback. This wrapper
runs the real profile command, forwards its output unchanged, and inspects the
MPEG-TS as it passes: at least one elementary stream must carry data within the
grace period, otherwise the process exits non-zero and Dispatcharr advances to
the next stream (the slate). A DRM-protected payload is rejected immediately,
and a source that keeps sending non-media bytes past the grace period is
stopped instead of being relayed forever. A source that is genuinely video-only
or audio-only is relayed as-is.

The slate URL itself is relayed as-is: the fallback must never be gated, and it
is the one stream that has to work for every channel profile.
"""
from __future__ import annotations

import argparse
import json
import os
import select
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

PACKET = 188
SYNC = 0x47
VIDEO_TYPES = {0x01, 0x02, 0x10, 0x1B, 0x1F, 0x20, 0x24, 0x33, 0x42, 0xEA}
AUDIO_TYPES = {0x03, 0x04, 0x0F, 0x11, 0x1C, 0x81, 0x82, 0x87, 0x8A}
PRIVATE_AUDIO = {0x6A, 0x7A, 0x7B, 0x7C, 0x81, 0x82, 0x85, 0x86}
INVALID_SIGNATURES = {
    b"ARCVIDEO-PROTECTED": "DRM-protected stream (ARCVIDEO-PROTECTED)",
}
DEFAULT_GRACE = 15.0
UA = "Mozilla/5.0"


class MediaWatch:
    """Track whether the relayed stream carries decodable audio or video.

    Handles both MPEG-TS (Streamlink's muxed output, FFmpeg's muxer) and
    fragmented MP4 (Streamlink passes HLS fMP4 segments through unchanged).
    """

    def __init__(self) -> None:
        self.buffer = b""
        self.format = ""
        self.video = False
        self.audio = False
        self.payload = False
        self.invalid = ""
        self.pmt_pids: set[int] = set()
        self.video_pids: set[int] = set()
        self.audio_pids: set[int] = set()

    @property
    def ready(self) -> bool:
        # A source may legitimately carry video only or audio only.
        return not self.invalid and (self.video or self.audio) and self.payload

    def feed(self, data: bytes) -> None:
        self.buffer += data
        for signature, reason in INVALID_SIGNATURES.items():
            if self.buffer.startswith(signature):
                self.invalid = reason
                self.buffer = b""
                return
        if not self.format and not self._sniff():
            return
        if self.format == "mp4":
            self._feed_mp4()
        else:
            self._feed_ts()

    def _sniff(self) -> bool:
        if len(self.buffer) < 12:
            return False
        if self.buffer[4:8] == b"ftyp":
            self.format = "mp4"
            return True
        if self.buffer[0] == SYNC and (len(self.buffer) < PACKET + 1
                                       or self.buffer[PACKET] == SYNC):
            self.format = "ts"
            return True
        self.buffer = self.buffer[1:]
        return False

    def _feed_ts(self) -> None:
        while len(self.buffer) >= PACKET:
            start = self.buffer.find(bytes([SYNC]))
            if start < 0:
                self.buffer = b""
                return
            if start:
                self.buffer = self.buffer[start:]
                if len(self.buffer) < PACKET:
                    return
            if len(self.buffer) > PACKET and self.buffer[PACKET] != SYNC:
                self.buffer = self.buffer[1:]
                continue
            self._packet(self.buffer[:PACKET])
            self.buffer = self.buffer[PACKET:]
            if self.ready:
                self.buffer = b""
                return

    def _packet(self, packet: bytes) -> None:
        if not packet[1] & 0x40:
            return
        pid = ((packet[1] & 0x1F) << 8) | packet[2]
        offset = 4
        if packet[3] & 0x20:
            offset += 1 + packet[4]
        payload = packet[offset:]
        if not payload:
            return
        if pid == 0 or pid in self.pmt_pids:
            section = self._section(payload)
            if section is None:
                return
            if section[0] == 0x00:
                self._pat(section)
            elif section[0] == 0x02:
                self._pmt(section)
        elif pid in self.video_pids:
            self.video = True
            self.payload = True
        elif pid in self.audio_pids:
            self.audio = True
            self.payload = True

    def _section(self, payload: bytes) -> bytes | None:
        pointer = payload[0]
        section = payload[1 + pointer:]
        if len(section) < 3:
            return None
        length = ((section[1] & 0x0F) << 8) | section[2]
        if len(section) < 3 + length:
            return None
        return section[:3 + length]

    def _pat(self, section: bytes) -> None:
        if section[0] != 0x00:
            return
        index = 8
        while index + 4 <= len(section) - 4:
            program = (section[index] << 8) | section[index + 1]
            pid = ((section[index + 2] & 0x1F) << 8) | section[index + 3]
            if program:
                self.pmt_pids.add(pid)
            index += 4

    def _pmt(self, section: bytes) -> None:
        if section[0] != 0x02 or len(section) < 12:
            return
        end = len(section)
        program_info = ((section[10] & 0x0F) << 8) | section[11]
        index = 12 + program_info
        while index + 5 <= end - 4:
            kind = section[index]
            pid = ((section[index + 1] & 0x1F) << 8) | section[index + 2]
            es_info = ((section[index + 3] & 0x0F) << 8) | section[index + 4]
            if kind in VIDEO_TYPES:
                self.video_pids.add(pid)
            elif kind in AUDIO_TYPES:
                self.audio_pids.add(pid)
            elif kind == 0x06:
                if self._audio_descriptor(section, index + 5, es_info):
                    self.audio_pids.add(pid)
            elif kind == 0x80:
                self.audio_pids.add(pid)
            index += 5 + es_info

    @staticmethod
    def _audio_descriptor(section: bytes, start: int, length: int) -> bool:
        index = start
        end = start + length
        while index + 2 <= end:
            tag = section[index]
            size = section[index + 1]
            if tag in PRIVATE_AUDIO:
                return True
            index += 2 + size
        return False

    def _feed_mp4(self) -> None:
        while len(self.buffer) >= 8:
            size = int.from_bytes(self.buffer[0:4], "big")
            kind = self.buffer[4:8]
            header = 8
            if size == 1:
                if len(self.buffer) < 16:
                    return
                size = int.from_bytes(self.buffer[8:16], "big")
                header = 16
            if size < header:
                self.buffer = self.buffer[1:]
                continue
            if size == 0:
                size = len(self.buffer)
            if len(self.buffer) < size:
                return
            box = self.buffer[header:size]
            if kind == b"moov":
                for child, payload in self._boxes(box):
                    if child == b"trak":
                        self._trak(payload)
            elif kind in (b"moof", b"mdat"):
                self.payload = True
            self.buffer = self.buffer[size:]
            if self.ready:
                self.buffer = b""
                return

    def _trak(self, box: bytes) -> None:
        for child, payload in self._boxes(box):
            if child == b"mdia":
                for name, media in self._boxes(payload):
                    if name == b"hdlr" and len(media) >= 12:
                        handler = media[8:12]
                        self.video = self.video or handler == b"vide"
                        self.audio = self.audio or handler == b"soun"

    @staticmethod
    def _boxes(box: bytes):
        index = 0
        while index + 8 <= len(box):
            size = int.from_bytes(box[index:index + 4], "big")
            kind = box[index + 4:index + 8]
            if size < 8 or index + size > len(box):
                return
            yield kind, box[index + 8:index + size]
            index += size


def is_slate(url: str) -> bool:
    return urlsplit(url).path.endswith("/slate.ts")


def relay(url: str) -> int:
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            while True:
                chunk = response.read(65536)
                if not chunk:
                    return 0
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
    except (urllib.error.URLError, OSError) as error:
        print(f"stream_guard: slate relay failed: {error}", file=sys.stderr)
        return 1


def header_entry(path: str, url: str) -> dict:
    if not path:
        return {}
    try:
        with open(path, encoding="utf-8") as handle:
            payload = json.load(handle) or {}
        if isinstance(payload, dict):
            return payload.get(url) or {}
    except (OSError, ValueError):
        return {}
    return {}


def ffmpeg(args, url: str, headers: bool) -> list[str]:
    entry = header_entry(args.map, url) if headers else {}
    target = entry.get("url") or url
    user_agent = entry.get("user_agent") or args.user_agent
    base = ["ffmpeg", "-v", "error", "-fflags", "+genpts+discardcorrupt"]
    if user_agent:
        base += ["-user_agent", user_agent]
    if headers and entry.get("referer"):
        base += ["-headers", f"Referer: {entry['referer']}\r\n"]
    return base + ["-i", target, "-map", "0", "-max_interleave_delta", "100K",
                   "-c", "copy", "-mpegts_flags",
                   "+pat_pmt_at_frames+resend_headers+initial_discontinuity",
                   "-f", "mpegts", "pipe:1"]


def command(args, url: str) -> list[str]:
    python = sys.executable or "python3"
    if args.delegate == "streamlink":
        base = ["streamlink", "--loglevel", "error"]
        if args.insecure:
            base.append("--http-no-ssl-verify")
        base += ["--http-header", f"User-Agent={args.user_agent}",
                 "--ffmpeg-fout", "mpegts", "--stdout", url, "best"]
        return base
    if args.delegate == "headers":
        base = [python, "/data/import/scripts/streamlink_headers.py"]
        if args.insecure:
            base.append("--insecure")
        if args.map:
            base += ["--map", args.map]
        return base + [url]
    if args.delegate == "ytdlp":
        return ["yt-dlp", "--hls-use-mpegts",
                "-f", "bv*[height<=720]+ba/b[height<=720]/bv*+ba/b",
                "-o", "-", url]
    return ffmpeg(args, url, args.delegate == "ffmpeg-headers")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--delegate",
                        choices=("streamlink", "headers", "ffmpeg",
                                 "ffmpeg-headers", "ffmpeg-loop", "ytdlp"),
                        default="streamlink")
    parser.add_argument("--user-agent", default=UA)
    parser.add_argument("--map", default="/data/import/config/stream-headers.json")
    parser.add_argument("--insecure", action="store_true")
    parser.add_argument("--grace", type=float, default=DEFAULT_GRACE)
    parser.add_argument("url")
    args = parser.parse_args(argv)

    if is_slate(args.url):
        return relay(args.url)

    executable = command(args, args.url)[0]
    if shutil.which(executable) is None:
        print(f"stream_guard: {executable} not found", file=sys.stderr)
        return 1

    loop = args.delegate == "ffmpeg-loop"
    while True:
        child = subprocess.Popen(command(args, args.url), stdout=subprocess.PIPE)
        watch = MediaWatch()
        deadline = time.monotonic() + args.grace

        def stop(*_):
            if child.poll() is None:
                child.kill()
            sys.exit(0)

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)

        try:
            while True:
                if deadline and not watch.ready and time.monotonic() >= deadline:
                    print("stream_guard: no audio/video within "
                          f"{args.grace:.0f}s", file=sys.stderr)
                    child.kill()
                    child.wait(timeout=5)
                    return 1
                timeout = None
                if deadline:
                    timeout = max(0.0, deadline - time.monotonic())
                readable, _, _ = select.select([child.stdout], [], [], timeout)
                if not readable:
                    print("stream_guard: no audio/video within "
                          f"{args.grace:.0f}s", file=sys.stderr)
                    child.kill()
                    child.wait(timeout=5)
                    return 1
                chunk = os.read(child.stdout.fileno(), 65536)
                if not chunk:
                    break
                if not watch.ready:
                    watch.feed(chunk)
                    if watch.invalid:
                        print(f"stream_guard: {watch.invalid}", file=sys.stderr)
                        child.kill()
                        child.wait(timeout=5)
                        return 1
                    if watch.ready:
                        deadline = 0
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
        except BrokenPipeError:
            child.kill()
            child.wait()
            return 0

        code = child.wait()
        if code == 0 and not watch.ready:
            return 1
        if loop and code == 0 and watch.ready:
            continue
        return code


if __name__ == "__main__":
    sys.exit(main())
