#!/usr/bin/env python3
"""Generate a synthetic Snort3 alert_json stream for the backend benchmark.

The corpus keeps Snort 3's ``alert_json`` shape (one flat JSON object per line,
``seconds`` plus the alert fields) and adds the collector-side GeoIP output
(``src_geo_country`` / flat ``src_geo_latitude``/``src_geo_longitude`` and the
destination equivalents) so every backend can render the same country panels
without an enrichment step in the harness.

Addresses come from the documentation ranges (TEST-NET-1/2/3), so a committed
corpus never carries a real host.

Usage:
  gen_alerts.py --output /data/alerts.json --summary /out/generated.json \
                --rate 200 --duration 1800 --seed 14893
"""

import argparse
import json
import random
import signal
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

SIGNATURES = [
    # (sid, msg, class, priority)
    (2000001, "ET SCAN zq7marker Nmap Scripting Engine User-Agent", "attempted-recon", 2),
    (2000002, "ET SCAN Potential SSH Scan", "attempted-recon", 2),
    (2000003, "ET MALWARE Possible Cobalt Strike Beacon", "trojan-activity", 1),
    (2000004, "ET POLICY Outbound DNS Query to Known Sinkhole", "policy-violation", 3),
    (2000005, "ET EXPLOIT Apache Log4j RCE Attempt", "attempted-admin", 1),
    (2000006, "ET WEB_SERVER SQL Injection Attempt", "web-application-attack", 1),
    (2000007, "ET DOS Possible SYN Flood", "attempted-dos", 2),
    (2000008, "ET ADWARE_PUP Suspicious Installer Download",
     "potentially-unwanted-program", 3),
    (2000009, "ET TROJAN Generic CnC Checkin", "trojan-activity", 1),
    (2000010, "ET INFO TLS Handshake to Rare SNI", "misc-activity", 3),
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


def geo(rng):
    country, lat, lon = rng.choice(COUNTRIES)
    return {
        "country": country,
        "latitude": round(lat + rng.uniform(-0.1, 0.1), 4),
        "longitude": round(lon + rng.uniform(-0.1, 0.1), 4),
    }


def alert(rng, now, pkt_num):
    sid, msg, alert_class, priority = rng.choice(SIGNATURES)
    src = MARKER_IP if rng.random() < 0.001 else public_ip(rng)
    if src == MARKER_IP:
        msg = SIGNATURES[0][1]
    dst = rng.choice(LAN_HOSTS)
    src_geo = geo(rng)
    dst_geo = geo(rng)
    return {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S.%f") + "+0000",
        "seconds": round(now.timestamp(), 6),
        "alert_time": now.strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z",
        "action": "blocked" if rng.random() < 0.15 else "allowed",
        "gid": 1,
        "sid": sid,
        "rev": 3,
        "msg": msg,
        "class": alert_class,
        "priority": priority,
        "proto": rng.choice(["TCP", "TCP", "UDP", "ICMP"]),
        "src_addr": src,
        "src_port": rng.randint(1024, 65535),
        "dst_addr": dst,
        "dst_port": rng.choice(PORTS),
        "dir": rng.choice(["C2S", "S2C"]),
        "device": "br-lan",
        "iface": "br-lan",
        "pkt_num": pkt_num,
        "src_geo_country": src_geo["country"],
        "src_geo_latitude": src_geo["latitude"],
        "src_geo_longitude": src_geo["longitude"],
        "dest_geo_country": dst_geo["country"],
        "dest_geo_latitude": dst_geo["latitude"],
        "dest_geo_longitude": dst_geo["longitude"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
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

    by_priority = Counter()
    by_action = Counter()
    by_class = Counter()
    marker = 0
    started = time.time()
    stop = {"now": False}

    def on_term(signum, frame):
        stop["now"] = True

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGINT, on_term)

    written = 0
    pkt_num = 0
    deadline = started + args.duration if args.duration else None
    window = time.time()
    in_window = 0

    with out.open("a", buffering=1) as handle:
        while not stop["now"] and (deadline is None or time.time() < deadline):
            now = datetime.now(timezone.utc)
            rec = alert(rng, now, pkt_num)
            pkt_num += 1
            handle.write(json.dumps(rec, separators=(",", ":")) + "\n")
            by_priority[rec["priority"]] += 1
            by_action[rec["action"]] += 1
            by_class[rec["class"]] += 1
            if MARKER_TEXT in rec["msg"]:
                marker += 1
            written += 1
            in_window += 1
            # Fixed-rate pacing with drift compensation.
            elapsed = time.time() - window
            target = in_window / args.rate
            if elapsed < target:
                time.sleep(min(target - elapsed, 0.25))
            elif elapsed > 2 * target and in_window > args.rate:
                window, in_window = time.time(), 0

    summary = {
        "started_epoch": int(started),
        "events": written,
        "seconds": round(time.time() - started, 1),
        "eps": round(written / max(time.time() - started, 1e-6), 1),
        "by_priority": dict(sorted(by_priority.items())),
        "by_action": dict(sorted(by_action.items())),
        "by_class": dict(sorted(by_class.items())),
        "marker_events": marker,
        "seed": args.seed,
        "rate": args.rate,
    }
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary), file=sys.stderr)


if __name__ == "__main__":
    main()
