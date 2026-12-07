#!/usr/bin/env python3
"""Generate a synthetic Suricata EVE JSON stream for the backend benchmark.

The corpus keeps EVE's shape (one JSON object per line, `event_type`
discriminated, `alert.*` nested) and adds the two fields a collector-side GeoIP
stage would produce (`src_geo_country`, `src_geo_latitude`, `src_geo_longitude`)
so every backend can render the same country panel without an enrichment step
in the harness.

Addresses come from the documentation ranges (TEST-NET-1/2/3 and 192.0.2.0/24),
so a committed corpus never carries a real host.

It also emits a device syslog stream (`--syslog-output`) shaped like the lines
openwrt-iac forwards from logd (dnsmasq, honk, CrowdSec), so the correlation
query has a second source on the same timeline.

Usage:
  gen_eve.py --output /data/eve.json --syslog-output /data/syslog.json \
             --summary /out/generated.json --rate 200 --duration 1800 --seed 14893
"""

import argparse
import json
import random
import signal
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

SIGNATURES = [
    # (signature_id, signature, category, severity)
    (2000001, "ET SCAN zq7marker Nmap Scripting Engine User-Agent", "Attempted Information Leak", 2),
    (2000002, "ET SCAN Potential SSH Scan", "Attempted Information Leak", 2),
    (2000003, "ET MALWARE Possible Cobalt Strike Beacon", "A Network Trojan was detected", 1),
    (2000004, "ET POLICY Outbound DNS Query to Known Sinkhole", "Potential Corporate Privacy Violation", 3),
    (2000005, "ET EXPLOIT Apache Log4j RCE Attempt", "Attempted Administrator Privilege Gain", 1),
    (2000006, "ET WEB_SERVER SQL Injection Attempt", "Web Application Attack", 1),
    (2000007, "ET DOS Possible SYN Flood", "Attempted Denial of Service", 2),
    (2000008, "ET ADWARE_PUP Suspicious Installer Download", "Potentially Unwanted Software", 3),
    (2000009, "ET TROJAN Generic CnC Checkin", "A Network Trojan was detected", 1),
    (2000010, "ET INFO TLS Handshake to Rare SNI", "Misc activity", 3),
]

# Land-based city anchors: jittering around a country centroid produced visible
# rectangles and put points in the sea, so each country offers real cities and a
# small (~10 km) jitter instead.
CITIES = {
    "CN": [(39.9042, 116.4074), (31.2304, 121.4737), (22.5431, 114.0579)],
    "US": [(40.7128, -74.0060), (34.0522, -118.2437), (41.8781, -87.6298)],
    "RU": [(55.7558, 37.6173), (59.9343, 30.3351), (56.8389, 60.6057)],
    "NL": [(52.3676, 4.9041), (51.9244, 4.4777), (52.0907, 5.1214)],
    "SG": [(1.3521, 103.8198)],
    "BR": [(-23.5505, -46.6333), (-22.9068, -43.1729), (-15.7939, -47.8828)],
}
COUNTRIES = [(code, lat, lon) for code, cities in CITIES.items() for lat, lon in cities]

PUBLIC_NETS = ["192.0.2", "198.51.100", "203.0.113"]
LAN_HOSTS = ["192.0.2.10", "192.0.2.11", "192.0.2.12"]
PORTS = [22, 53, 80, 443, 445, 8080, 8443, 3389, 21, 25]
MARKER_TEXT = "zq7marker"
MARKER_IP = "203.0.113.77"


def public_ip(rng):
    return "%s.%d" % (rng.choice(PUBLIC_NETS), rng.randint(1, 254))


def community_id(rng):
    return "1:%032x" % rng.getrandbits(128)


def event(rng, now):
    kind = rng.choices(
        ["alert", "dns", "tls", "http", "flow"], weights=[15, 25, 20, 15, 25]
    )[0]
    src = MARKER_IP if rng.random() < 0.001 else public_ip(rng)
    dest = rng.choice(LAN_HOSTS)
    base = {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z",
        "flow_id": rng.getrandbits(63),
        "in_iface": "br-lan",
        "event_type": kind,
        "src_ip": src,
        "src_port": rng.randint(1024, 65535),
        "dest_ip": dest,
        "dest_port": rng.choice(PORTS),
        "proto": rng.choice(["TCP", "UDP"]),
        "community_id": community_id(rng),
    }
    country, lat, lon = rng.choice(COUNTRIES)
    base["src_geo_country"] = country
    base["src_geo_latitude"] = round(lat + rng.uniform(-2, 2), 4)
    base["src_geo_longitude"] = round(lon + rng.uniform(-2, 2), 4)
    dest_country, dest_lat, dest_lon = rng.choice(COUNTRIES)
    base["dest_geo_country"] = dest_country
    base["dest_geo_latitude"] = round(dest_lat + rng.uniform(-2, 2), 4)
    base["dest_geo_longitude"] = round(dest_lon + rng.uniform(-2, 2), 4)

    if kind == "alert":
        sid, signature, category, severity = rng.choice(SIGNATURES)
        if src == MARKER_IP:
            signature = SIGNATURES[0][1]
        base["alert"] = {
            "action": "allowed",
            "gid": 1,
            "signature_id": sid,
            "rev": 3,
            "signature": signature,
            "category": category,
            "severity": severity,
            "source": {"ip": src, "port": base["src_port"]},
            "target": {"ip": dest, "port": base["dest_port"]},
        }
    elif kind == "dns":
        base["dns"] = {
            "version": 2,
            "type": rng.choice(["query", "answer"]),
            "rrname": rng.choice(
                ["example.com", "telemetry.example.net", "update.example.org"]
            ),
            "rcode": "NOERROR",
        }
    elif kind == "tls":
        base["tls"] = {
            "sni": rng.choice(["example.com", "cdn.example.net"]),
            "version": "TLS 1.3",
            "ja3": {"hash": "%032x" % rng.getrandbits(128)},
        }
    elif kind == "http":
        base["http"] = {
            "hostname": "example.com",
            "url": "/" + rng.choice(["index.html", "api/v1/health", "login"]),
            "http_method": rng.choice(["GET", "POST"]),
            "status": rng.choice([200, 200, 301, 404, 500]),
        }
    else:
        base["flow"] = {
            "pkts_toserver": rng.randint(1, 40),
            "pkts_toclient": rng.randint(1, 40),
            "bytes_toserver": rng.randint(60, 9000),
            "bytes_toclient": rng.randint(60, 9000),
            "start": (now - timedelta(seconds=rng.randint(1, 30))).isoformat(),
        }
    return base


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    parser.add_argument("--syslog-output", default="")
    parser.add_argument("--summary", required=True)
    parser.add_argument("--rate", type=int, default=200)
    parser.add_argument("--duration", type=int, default=0, help="0 = until SIGTERM")
    parser.add_argument("--seed", type=int, default=14893)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    summary_path = Path(args.summary)
    summary_path.parent.mkdir(parents=True, exist_ok=True)

    counts = Counter()
    started = time.time()
    stop = {"now": False}

    def on_term(signum, frame):
        stop["now"] = True

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    written = 0
    syslog_written = 0
    deadline = started + args.duration if args.duration else None
    window = time.time()
    in_window = 0
    syslog_handle = None
    if args.syslog_output:
        syslog_path = Path(args.syslog_output)
        syslog_path.parent.mkdir(parents=True, exist_ok=True)
        syslog_handle = syslog_path.open("a", buffering=1)

    with out.open("a", buffering=1) as handle:
        while not stop["now"] and (deadline is None or time.time() < deadline):
            now = datetime.now(timezone.utc)
            rec = event(rng, now)
            handle.write(json.dumps(rec, separators=(",", ":")) + "\n")
            counts[rec["event_type"]] += 1
            if MARKER_TEXT in json.dumps(rec.get("alert", {})):
                counts["marker"] += 1
            written += 1
            if syslog_handle and written % 10 == 0:
                app = rng.choice(["dnsmasq", "honk", "crowdsec"])
                if rec["event_type"] == "alert":
                    app = "crowdsec"
                message = "%s: %s %s -> %s:%s" % (
                    app, rec["event_type"], rec["src_ip"], rec["dest_ip"], rec["dest_port"]
                )
                if rng.random() < 0.05:
                    message = "crowdsec: decision ban %s (zq7marker)" % MARKER_IP
                syslog_handle.write(json.dumps({
                    "timestamp": rec["timestamp"],
                    "app": app,
                    "host": "bench-router",
                    "facility": "daemon",
                    "message": message,
                    "src_ip": rec["src_ip"],
                }, separators=(",", ":")) + "\n")
                syslog_written += 1
                counts["syslog"] += 1
            in_window += 1
            # Fixed-rate pacing with drift compensation.
            elapsed = time.time() - window
            target = in_window / args.rate
            if elapsed < target:
                time.sleep(min(target - elapsed, 0.25))
            elif elapsed > 2 * target and in_window > args.rate:
                window, in_window = time.time(), 0

    if syslog_handle:
        syslog_handle.close()

    summary = {
        "started_epoch": int(started),
        "events": written,
        "syslog_events": syslog_written,
        "seconds": round(time.time() - started, 1),
        "eps": round(written / max(time.time() - started, 1e-6), 1),
        "by_event_type": dict(counts),
        "seed": args.seed,
        "rate": args.rate,
    }
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary), file=sys.stderr)


if __name__ == "__main__":
    main()
