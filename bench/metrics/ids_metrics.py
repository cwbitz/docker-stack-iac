#!/usr/bin/env python3
"""Expose the Snort3 metric family the router publishes through its node exporter.

The real device runs `engine-metrics.py` behind
`prometheus-node-exporter-lua`; this mock serves the same `snort3_*` series
(plus a few node series) so the bench can run the Prometheus side of the
comparison without a router.
"""

import random
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

START = time.time()
STATE = {"alerts": 0, "drops": 0, "packets": 0, "sessions": 0}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/metrics":
            self.send_response(404)
            self.end_headers()
            return
        elapsed = time.time() - START
        # ~2.5 alerts/s, a little packet loss, steady traffic.
        STATE["alerts"] = int(elapsed * 2.5) + random.randint(0, 3)
        STATE["drops"] = int(elapsed * 0.05)
        STATE["packets"] = int(elapsed * 1200)
        STATE["sessions"] = int(elapsed * 40)
        lines = [
            "# HELP snort3_engine_up 1 when the engine is running",
            "# TYPE snort3_engine_up gauge",
            'snort3_engine_up{engine="snort3"} 1',
            "# TYPE snort3_alerts_total counter",
            f'snort3_alerts_total{{engine="snort3"}} {STATE["alerts"]}',
            "# TYPE snort3_drops_total counter",
            f'snort3_drops_total{{engine="snort3"}} {STATE["drops"]}',
            "# TYPE snort3_packets_total counter",
            f'snort3_packets_total{{engine="snort3"}} {STATE["packets"]}',
            "# TYPE snort3_sessions_total counter",
            f'snort3_sessions_total{{engine="snort3"}} {STATE["sessions"]}',
            "# TYPE snort3_rules_info gauge",
            'snort3_rules_info{engine="snort3",source="vrt"} 1',
            'snort3_rules_files{engine="snort3",source="vrt"} 5',
            'snort3_rules_count{engine="snort3",source="vrt"} 30000',
            'snort3_rules_update_success{engine="snort3"} 1',
            'snort3_rules_update_http_status{engine="snort3"} 200',
            f'snort3_rules_age_seconds{{engine="snort3"}} {int(elapsed) % 3600}',
            'snort3_forward_up{engine="snort3"} 1',
            f'snort3_forward_events_total{{engine="snort3"}} {STATE["alerts"]}',
            'snort3_forward_dropped_total{engine="snort3"} 0',
            "# TYPE node_load1 gauge",
            "node_load1 0.42",
            "# TYPE node_memory_MemAvailable_bytes gauge",
            "node_memory_MemAvailable_bytes 1200000000",
        ]
        body = ("\n".join(lines) + "\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 9100), Handler).serve_forever()
