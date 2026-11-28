#!/usr/bin/env python3
"""Expose the IDS metric family the router publishes through its node exporter.

The real device runs `ids-metrics.py` behind `prometheus-node-exporter-lua`; this
mock serves the same `ids_*` series (plus a few node series) so the bench can run
the Prometheus side of the comparison without a router.
"""

import random
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

START = time.time()
STATE = {"alerts": 0, "drops": 0, "packets": 0, "flows": 0}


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
        STATE["flows"] = int(elapsed * 40)
        lines = [
            "# HELP ids_up 1 when the engine is running",
            "# TYPE ids_up gauge",
            'ids_up{engine="suricata"} 1',
            "# TYPE ids_alerts_total counter",
            f'ids_alerts_total{{engine="suricata"}} {STATE["alerts"]}',
            "# TYPE ids_drops_total counter",
            f'ids_drops_total{{engine="suricata"}} {STATE["drops"]}',
            "# TYPE ids_packets_total counter",
            f'ids_packets_total{{engine="suricata"}} {STATE["packets"]}',
            "# TYPE ids_flows_total counter",
            f'ids_flows_total{{engine="suricata"}} {STATE["flows"]}',
            "# TYPE ids_rules_files gauge",
            'ids_rules_info{engine="suricata",tier="1"} 1',
            'ids_rules_files{engine="suricata",tier="1"} 5',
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
