#!/usr/bin/env python3
"""Serve the map directory with HTTP Range support and CORS.

PMTiles clients fetch byte ranges from a single archive; `http.server` does not
implement Range, so this small handler does it (plus CORS for the page).

Usage: serve.py [--port 8082]
"""

import argparse
import os
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
RANGE = re.compile(r"bytes=(\d*)-(\d*)")


class Handler(BaseHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Access-Control-Expose-Headers", "Content-Range, Accept-Ranges, Content-Length")
        super().end_headers()

    def do_HEAD(self):
        relative = self.path.split("?")[0].lstrip("/") or "index.html"
        if relative.endswith("/"):
            relative += "index.html"
        path = (HERE / relative).resolve()
        if not str(path).startswith(str(HERE)) or not path.is_file():
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", self.guess_type(path.name))
        self.send_header("Content-Length", str(path.stat().st_size))
        self.end_headers()

    def do_GET(self):
        relative = self.path.split("?")[0].lstrip("/") or "index.html"
        if relative.endswith("/"):
            relative += "index.html"
        path = (HERE / relative).resolve()
        if not str(path).startswith(str(HERE)) or not path.is_file():
            self.send_error(404)
            return
        size = path.stat().st_size
        match = RANGE.match(self.headers.get("Range", ""))
        if match:
            start = int(match.group(1) or 0)
            end = int(match.group(2)) if match.group(2) else size - 1
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            start, end = 0, size - 1
            self.send_response(200)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Type", self.guess_type(path.name))
        self.send_header("Content-Length", str(end - start + 1))
        self.end_headers()
        with path.open("rb") as handle:
            handle.seek(start)
            self.wfile.write(handle.read(end - start + 1))

    @staticmethod
    def guess_type(name):
        if name.endswith(".html"):
            return "text/html; charset=utf-8"
        if name.endswith(".js"):
            return "application/javascript"
        if name.endswith(".css"):
            return "text/css"
        if name.endswith(".json") or name.endswith(".geojson"):
            return "application/json"
        if name.endswith(".pmtiles"):
            return "application/vnd.pmtiles"
        return "application/octet-stream"

    def log_message(self, *args):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8082)
    args = parser.parse_args()
    ThreadingHTTPServer(("0.0.0.0", args.port), Handler).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
