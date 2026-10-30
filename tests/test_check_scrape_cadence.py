"""Coverage for ``scripts/check_scrape_cadence.py``.

Every case serves a canned Prometheus API from a loopback HTTP server, so the
checker is exercised end to end without a real stack.
"""
from __future__ import annotations

import contextlib
import http.server
import json
import threading
import urllib.parse


class Stub(http.server.BaseHTTPRequestHandler):
    """Answer the count query the checker sends."""

    counts: dict[str, int] = {}

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/v1/query":
            query = urllib.parse.parse_qs(parsed.query).get("query", [""])[0]
            assert "count_over_time" in query, query
            payload = {
                "status": "success",
                "data": {
                    "resultType": "vector",
                    "result": [
                        {
                            "metric": {"__name__": "up", "instance": instance, "job": "node-exporter"},
                            "value": [0, str(count)],
                        }
                        for instance, count in self.counts.items()
                    ],
                },
            }
        else:
            self.send_error(404)
            return
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: object) -> None:
        pass


@contextlib.contextmanager
def prometheus(counts: dict[str, int]):
    handler = type("BoundStub", (Stub,), {"counts": counts})
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_matching_cadence_passes(run_python):
    with prometheus({"node-a": 20}) as url:
        result = run_python("check_scrape_cadence.py", "--url", url, "--interval", "15s")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "15.0s" in result.stdout
    assert "ok" in result.stdout
    assert "OK (1 instance" in result.stdout


def test_slower_cadence_fails(run_python):
    with prometheus({"node-a": 5}) as url:
        result = run_python("check_scrape_cadence.py", "--url", url, "--interval", "15s")

    assert result.returncode == 1, result.stdout + result.stderr
    assert "60.0s" in result.stdout
    assert "FAIL" in result.stdout
    assert "node-a" in result.stderr


def test_intermediate_cadence_warns_without_failing(run_python):
    with prometheus({"node-a": 10}) as url:
        result = run_python("check_scrape_cadence.py", "--url", url, "--interval", "15s")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "30.0s" in result.stdout
    assert "warn" in result.stdout


def test_declared_interval_scales_the_threshold(run_python):
    with prometheus({"node-a": 5}) as url:
        result = run_python("check_scrape_cadence.py", "--url", url, "--interval", "1m")

    assert result.returncode == 0, result.stdout + result.stderr
    assert "60.0s" in result.stdout
    assert "ok" in result.stdout


def test_no_series_exits_2(run_python):
    with prometheus({}) as url:
        result = run_python("check_scrape_cadence.py", "--url", url, "--interval", "15s")

    assert result.returncode == 2
    assert "no node-exporter/crowdsec series" in result.stderr


def test_unreachable_api_exits_2(run_python):
    result = run_python("check_scrape_cadence.py", "--url", "http://127.0.0.1:1", "--interval", "15s")

    assert result.returncode == 2
    assert "cannot query the Prometheus API" in result.stderr


def test_invalid_interval_exits_2(run_python):
    result = run_python("check_scrape_cadence.py", "--url", "http://127.0.0.1:1", "--interval", "fast")

    assert result.returncode == 2
    assert "not a Prometheus duration" in result.stderr
