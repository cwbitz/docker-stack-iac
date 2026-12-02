#!/usr/bin/env python3
"""Report catalog hosts whose honk route does not match the channel country.

Usage: report_iptv_routing_gaps.py --metadata <metadata.yml> --routing-dir <dir>
                                   [--out <gaps.yml>] [--limit 40]

The generated ``*.dae`` files carry one ``qname(full: "host") -> googledns_CC``
rule per catalog host. A host that a country's channel needs but that is routed
to the shared ``IPTV`` group (or to another country, or not routed at all) reaches
the wrong egress: the CDN sees a different region and answers 403/404. The report
groups the channels by host and shows the route it currently has, the countries
that need it, and the one it should have.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import os
import re
import sys

import yaml

GROUP = re.compile(r'qname\(full:\s*"([^"]+)"\)\s*->\s*([A-Za-z0-9_-]+)')


def load_routes(directory):
    routes = {}
    for path in glob.glob(os.path.join(directory, "*.dae")):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                match = GROUP.search(line)
                if match:
                    host, group = match.group(1).lower(), match.group(2)
                    routes.setdefault(host, group.lower().replace("googledns_", ""))
    return routes


def channel_hosts(entry):
    hosts = []
    for stream in entry.get("streams") or []:
        host = re.sub(r"^[a-z]+://", "", str(stream.get("url") or ""))
        host = host.split("/", 1)[0].split("?", 1)[0].split(":", 1)[0].lower()
        if host and not host.replace(".", "").isdigit():
            hosts.append(host)
    return hosts


def build_report(metadata, routes, shared_hosts):
    by_host = collections.defaultdict(lambda: {"countries": collections.Counter(),
                                               "channels": 0})
    for entry in metadata:
        code = str(entry.get("country_code") or "").strip().upper()
        if not code:
            continue
        for host in channel_hosts(entry):
            by_host[host]["countries"][code] += 1
            by_host[host]["channels"] += 1
    gaps = []
    for host, info in by_host.items():
        group = routes.get(host, "")
        countries = sorted(info["countries"], key=lambda c: -info["countries"][c])
        if host in shared_hosts or host.endswith(tuple(shared_hosts or ())):
            continue
        if group and group.upper() == countries[0]:
            continue
        if not group:
            reason = "unrouted"
        elif group.upper() in ("iptv", "direct"):
            reason = f"shared:{group}"
        else:
            reason = f"wrong-country:{group}"
        gaps.append({"host": host, "route": group or "-", "reason": reason,
                     "countries": countries,
                     "channels": info["channels"]})
    gaps.sort(key=lambda row: (-len(row["countries"]), -row["channels"], row["host"]))
    return gaps


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--metadata", required=True)
    parser.add_argument("--routing-dir", required=True)
    parser.add_argument("--out")
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args(argv)

    metadata = yaml.safe_load(open(args.metadata, encoding="utf-8")) or []
    routes = load_routes(args.routing_dir)
    shared_path = os.path.join(args.routing_dir, "iptv-shared-hosts.txt")
    shared = []
    if os.path.isfile(shared_path):
        with open(shared_path, encoding="utf-8") as handle:
            shared = [line.split()[0].lstrip("*.").lower()
                      for line in handle if line.strip()
                      and not line.startswith("#")]
    gaps = build_report(metadata, routes, shared)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            yaml.safe_dump({"gaps": gaps}, handle, allow_unicode=True,
                           sort_keys=False)
    print(json.dumps({"gaps": len(gaps), "top": gaps[:args.limit]}, indent=1,
                     default=str))
    return 0


if __name__ == "__main__":
    sys.exit(main())
