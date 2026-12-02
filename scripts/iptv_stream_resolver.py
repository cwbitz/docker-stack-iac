#!/usr/bin/env python3
"""Resolve a channel URL to its parser mode and stream MPEG-TS to stdout.

The resolver picks one mode per URL: a radio channel gets the synthetic-video
transcode, an HLS manifest is resolved by Streamlink at its best rendition, and
every other endpoint (a raw MPEG-TS URL, a `.php` resolver, a manifest Streamlink
cannot translate) is fetched by FFmpeg directly. HLS and non-HLS URLs reach the
upstream through the nginx-iptv edge, which owns the Referer/User-Agent/Cookie
injection and the ``sni: false`` / certificate rules; a DASH manifest is fetched
directly with its mapping headers because nginx does not rewrite DASH XML. The
direct FFmpeg input disables the HLS extension check, because public feeds serve
tokenized segment paths without a filename extension. The default output is a
remux (``-c copy``); set ``IPTV_RESOLVER_TRANSCODE=1`` for the NVENC whitelist
profile, with ``IPTV_RESOLVER_TRANSCODE_BITRATE`` / ``_MAXRATE`` / ``_BUFSIZE``
for the encoder ceiling.
"""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
import tempfile
import urllib.parse

import yaml

CONFIG_PATH = os.environ.get(
    "IPTV_RESOLVER_CONFIG", "/data/refresh/config/nginx-iptv/referers.yml")
LANGUAGES_PATH = os.environ.get(
    "IPTV_RESOLVER_LANGUAGES", "/data/refresh/generated/iptv-org/languages.yml")
STREAMLINK = os.environ.get("IPTV_RESOLVER_STREAMLINK", "streamlink")
FFMPEG = os.environ.get("IPTV_RESOLVER_FFMPEG", "ffmpeg")
TRANSCODE = os.environ.get("IPTV_RESOLVER_TRANSCODE", "0") == "1"
TRANSCODE_BITRATE = os.environ.get("IPTV_RESOLVER_TRANSCODE_BITRATE", "4M")
TRANSCODE_MAXRATE = os.environ.get("IPTV_RESOLVER_TRANSCODE_MAXRATE", "6M")
TRANSCODE_BUFSIZE = os.environ.get("IPTV_RESOLVER_TRANSCODE_BUFSIZE", "8M")
PREFLIGHT_TIMEOUT = float(os.environ.get("IPTV_RESOLVER_PREFLIGHT_TIMEOUT", "5"))
SORTING_EXCLUDES = os.environ.get("IPTV_RESOLVER_SORTING_EXCLUDES", ">1080p")
HLS_LIVE_EDGE = os.environ.get("IPTV_RESOLVER_HLS_LIVE_EDGE", "1")
DEBUG = os.environ.get("IPTV_RESOLVER_DEBUG", "0") == "1"
DEFAULT_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/147.0.7727.55 Safari/537.36")
_LANGUAGES = None


def quote(argv: list[str]) -> str:
    return " ".join(shlex.quote(part) for part in argv)


def with_query(url: str, query: str) -> str:
    return f"{url}?{query}" if query else url


def resolve_mapping(url: str, config: dict) -> tuple[dict | None, str]:
    """Return the operator mapping and the upstream URL for a channel URL."""
    proxy = urllib.parse.urlsplit(config.get("proxy_base") or "http://nginx-iptv")
    target = urllib.parse.urlsplit(url)
    if target.hostname != proxy.hostname:
        return None, url
    path = target.path
    mappings = config.get("mappings") or []
    for mapping in mappings:
        prefix = f"/{mapping.get('id')}/"
        if path.startswith(prefix):
            base_path = mapping.get("path") or "/"
            if not base_path.endswith("/"):
                base_path += "/"
            upstream = f"{mapping['scheme']}://{mapping['host']}{base_path}{path[len(prefix):]}"
            return mapping, with_query(upstream, target.query)
    for mapping in mappings:
        for root in mapping.get("root_paths") or []:
            if path.startswith(root):
                upstream = f"{mapping['scheme']}://{mapping['host']}{path}"
                return mapping, with_query(upstream, target.query)
    return None, url


def load_config() -> dict:
    try:
        with open(CONFIG_PATH, encoding="utf-8") as handle:
            config = yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError):
        return {}
    return config if isinstance(config, dict) else {}


def audio_language(tvg_id: str) -> str:
    """The channel's ISO 639-2 audio language, empty when it is unknown."""
    global _LANGUAGES
    if not tvg_id:
        return ""
    if _LANGUAGES is None:
        try:
            with open(LANGUAGES_PATH, encoding="utf-8") as handle:
                _LANGUAGES = yaml.safe_load(handle) or {}
        except (OSError, yaml.YAMLError):
            _LANGUAGES = {}
    return str((_LANGUAGES or {}).get(tvg_id) or "").strip()


def needs_proxy(mapping: dict | None, config: dict) -> bool:
    """True when the mapping must stay behind nginx (SNI-off or cert skip)."""
    if not mapping:
        return False
    if mapping.get("proxy") or mapping.get("sni") is False:
        return True
    targets = {redirect.get("to") for redirect in mapping.get("redirects") or []
               if redirect.get("to")}
    return any(target.get("proxy") or target.get("sni") is False
               for target in config.get("mappings") or []
               if target.get("id") in targets)


def mapping_headers(mapping: dict | None) -> dict[str, str]:
    if not mapping:
        return {}
    headers = {}
    if mapping.get("referer"):
        headers["Referer"] = mapping["referer"]
    if mapping.get("user_agent"):
        headers["User-Agent"] = mapping["user_agent"]
    if mapping.get("cookie"):
        headers["Cookie"] = mapping["cookie"]
    return headers


def prepare(url: str) -> tuple[str, dict[str, str]]:
    """Return the fetch URL and the headers it needs.

    A mapping flagged ``proxy: true`` (or one whose redirect target is) stays
    behind nginx, which owns the ``sni: false`` / certificate rules and rewrites
    HLS segment URLs. Every other mapping is fetched directly with its
    Referer/User-Agent/Cookie headers; a direct URL needs neither.
    """
    config = load_config()
    mapping, upstream = resolve_mapping(url, config)
    if mapping is None or needs_proxy(mapping, config):
        return url, {}
    return upstream, mapping_headers(mapping)


def streamlink_config(headers: dict[str, str]) -> str | None:
    if not headers:
        return None
    handle = tempfile.NamedTemporaryFile(
        "w", prefix="iptv-resolver-", suffix=".conf", delete=False)
    try:
        for key, value in headers.items():
            value = " ".join(str(value).split())
            if key == "Cookie":
                for part in value.split(";"):
                    part = part.strip()
                    if part:
                        handle.write(f"http-cookie={part}\n")
            else:
                handle.write(f"http-header={key}={value}\n")
    finally:
        handle.close()
    os.chmod(handle.name, 0o600)
    return handle.name


def streamlink_argv(config: str | None, *extra: str, hls: bool = False) -> list[str]:
    argv = [STREAMLINK]
    if config:
        argv += ["--config", config]
    if SORTING_EXCLUDES:
        argv += ["--stream-sorting-excludes", SORTING_EXCLUDES]
    if hls:
        argv += ["--hls-live-edge", HLS_LIVE_EDGE, "--hls-segment-stream-data"]
    return argv + list(extra)


def is_hls_url(url: str) -> bool:
    return urllib.parse.urlsplit(url).path.lower().endswith(".m3u8")


def streamlink_url(url: str, config: str | None) -> str | None:
    try:
        result = subprocess.run(
            streamlink_argv(config, "--stream-url", url, "best", hls=is_hls_url(url)),
            capture_output=True, text=True, timeout=PREFLIGHT_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return None
    resolved = result.stdout.strip()
    if result.returncode == 0 and resolved.startswith(("http://", "https://")):
        return resolved
    return None


def looks_like_manifest(url: str) -> bool:
    path = urllib.parse.urlsplit(url).path.lower()
    return path.endswith((".m3u8", ".mpd"))


def ffmpeg_headers(headers: dict[str, str]) -> list[str]:
    if not headers:
        return []
    lines = [f"{key}: {' '.join(str(value).split())}" for key, value in headers.items()]
    return ["-headers", "\r\n".join(lines) + "\r\n"]


def output_args() -> list[str]:
    args = ["-map", "0:v:0?", "-map", "0:a:0?"]
    if TRANSCODE:
        args += ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "ll",
                 "-b:v", TRANSCODE_BITRATE, "-maxrate", TRANSCODE_MAXRATE,
                 "-bufsize", TRANSCODE_BUFSIZE,
                 "-c:a", "aac", "-b:a", "128k"]
    else:
        args += ["-c", "copy"]
    args += ["-mpegts_flags",
             "+pat_pmt_at_frames+resend_headers+initial_discontinuity",
             "-f", "mpegts", "pipe:1"]
    return args


def radio_tail() -> list[str]:
    return [
        "-map", "0:v", "-map", "1:a",
        "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
        "-pix_fmt", "yuv420p", "-g", "25",
        "-c:a", "aac", "-b:a", "128k", "-max_interleave_delta", "100K",
        "-mpegts_flags",
        "+pat_pmt_at_frames+resend_headers+initial_discontinuity",
        "-f", "mpegts", "pipe:1",
    ]


def build(url: str, headers: dict[str, str], radio: bool = False,
          language: str = "") -> str:
    config = streamlink_config(headers)
    if radio:
        sink = [FFMPEG, "-hide_banner", "-loglevel", "error",
                "-f", "lavfi", "-i", "color=c=black:s=640x360:r=1",
                "-fflags", "+genpts+discardcorrupt",
                "-user_agent", DEFAULT_UA, "-i", url]
        sink += radio_tail()
        if config:
            os.unlink(config)
        return quote(sink)
    if looks_like_manifest(url) and streamlink_url(url, config):
        select = ["--hls-audio-select", language] if language else []
        source = streamlink_argv(config, *select, "--stdout", url, "best",
                                 hls=is_hls_url(url))
        sink = [FFMPEG, "-hide_banner", "-loglevel", "error", "-i", "pipe:0"]
        sink += output_args()
        command = f"{quote(source)} 2>/dev/null | {quote(sink)}"
        if config:
            return f"trap 'rm -f {shlex.quote(config)}' EXIT; {command}"
        return command
    if config:
        os.unlink(config)
    source = [FFMPEG, "-hide_banner", "-loglevel", "error"]
    source += ffmpeg_headers(headers)
    source += ["-extension_picky", "0", "-allowed_extensions", "ALL",
               "-i", url]
    source += output_args()
    return quote(source)


def main(argv: list[str]) -> int:
    radio = "--radio" in argv[1:]
    rest = [arg for arg in argv[1:] if arg != "--radio"]
    tvg_id = ""
    if "--tvg-id" in rest:
        index = rest.index("--tvg-id")
        value = rest[index + 1] if index + 1 < len(rest) else ""
        del rest[index:index + 2]
        if value.startswith(("http://", "https://", "rtsp://", "rtmp://",
                             "udp://", "rtp://")):
            rest.insert(0, value)
        else:
            tvg_id = value
    if not rest or not rest[0]:
        print("usage: iptv_stream_resolver.py [--radio] [--tvg-id <id>] <url>",
              file=sys.stderr)
        return 2
    upstream, headers = prepare(rest[0])
    command = build(upstream, headers, radio=radio,
                    language=audio_language(tvg_id))
    if DEBUG:
        print(f"iptv-resolver: {upstream}", file=sys.stderr)
    os.execvp("bash", ["bash", "-c", command])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
