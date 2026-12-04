#!/usr/bin/env python3
"""Provision the Snort3 dashboard and alerting next to the Suricata profile.

Reuses the builders in provision_ids_dashboard.py: the profile overrides the index pattern,
field catalog and saved-object ids, then rebuilds the same dashboard layout with
Snort3's alert_json field names. Run after provision_suricata.py; the two profiles own
separate index patterns and saved objects.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import provision_ids_dashboard as p

INDEX_PATTERN = "snort3-*"
INDEX_PATTERN_ID = "snort3-alerts"
DASHBOARD_ID = "snort3-overview"
TIME_FIELD = "alert_time"

FIELD_TYPES = {
    "alert_time": "date",
    "eve_time": "date",
    "timestamp": "keyword",
    "seconds": "double",
    "job": "keyword",
    "host": "keyword",
    "device": "keyword",
    "iface": "keyword",
    "proto": "keyword",
    "dir": "keyword",
    "src_addr": "ip",
    "dst_addr": "ip",
    "src_port": "integer",
    "dst_port": "integer",
    "gid": "long",
    "sid": "long",
    "rev": "long",
    "action": "keyword",
    "class": "keyword",
    "priority": "integer",
    "service": "keyword",
    "msg": "keyword",
    "src_geo_country": "keyword",
    "dest_geo_country": "keyword",
    "src_geo_location": "geo_point",
    "dest_geo_location": "geo_point",
}

SEARCH_SOURCE = json.dumps({"query": {"query": "", "language": "lucene"},
                            "filter": [], "index": INDEX_PATTERN_ID})


def configure():
    """Point provision_ids_dashboard.py's builders at the Snort3 profile."""
    p.INDEX_PATTERN = INDEX_PATTERN
    p.INDEX_PATTERN_ID = INDEX_PATTERN_ID
    p.DASHBOARD_ID = DASHBOARD_ID
    p.TIME_FIELD = TIME_FIELD
    p.FIELD_TYPES = FIELD_TYPES
    p.FIELDS = set(FIELD_TYPES)
    p.DESTINATION_NAME = os.environ.get("NTFY_DEST_SNORT3", "ntfy-snort3")
    p.CHANGED = 0


def detector():
    return {
        "name": "snort3-alert-volume",
        "description": "Snort3 alert volume per signature (1-minute buckets)",
        "time_field": TIME_FIELD,
        "indices": [INDEX_PATTERN],
        "feature_attributes": [{
            "feature_name": "alert_count",
            "feature_enabled": True,
            "aggregation_query": {"alert_count": {"value_count": {"field": "_id"}}},
        }],
        "filter_query": {"query_string": {"query": "*"}},
        "detection_interval": {"period": {"interval": 1, "unit": "Minutes"}},
        "window_delay": {"period": {"interval": 1, "unit": "Minutes"}},
        "category_field": [p.kw("msg")],
        "shingle_size": 8,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--os", default=os.environ.get("OPENSEARCH_URL",
                                                       "http://127.0.0.1:9200"))
    parser.add_argument("--osd", default=os.environ.get("OPENSEARCH_DASHBOARDS_URL",
                                                        "http://127.0.0.1:5601"))
    parser.add_argument("--refresh-interval-seconds", type=int,
                        default=int(os.environ.get("OSD_REFRESH_INTERVAL_SECONDS") or "300"))
    args = parser.parse_args()
    if args.refresh_interval_seconds < 5:
        parser.error("--refresh-interval-seconds must be at least 5")
    configure()

    p.put_index_template(args.os, "single-node", {
        "index_patterns": ["*"],
        "priority": 0,
        "template": {"settings": {"index": {"number_of_replicas": "0"}}},
    })
    p.ensure_single_node_replicas(args.os)

    p.put_index_template(args.os, "ids-snort3", {
        "index_patterns": [INDEX_PATTERN],
        "priority": 500,
        "template": {
            "settings": {"index": {"codec": "best_compression",
                                   "number_of_replicas": "0"}},
            "mappings": {
                "dynamic_templates": [{"strings": {
                    "match_mapping_type": "string",
                    "mapping": {"type": "keyword", "ignore_above": 1024}}}],
                "properties": {name: {"type": es_type}
                               for name, es_type in FIELD_TYPES.items()},
            },
        },
    })

    live_fields = p.index_fields(args.osd, INDEX_PATTERN).get("fields", [])
    fields = p.pattern_fields(live_fields)
    p.FIELDS.update(field["name"] for field in fields)
    p.put_object(args.osd, "index-pattern", INDEX_PATTERN_ID,
                 {"attributes": {"title": INDEX_PATTERN, "timeFieldName": TIME_FIELD,
                                 "fields": json.dumps(fields)}})

    p.vega_map(args.osd, "snort3-map-sources", "Sources IPs", "src_geo_location",
               color="#4EA1FF")
    p.vega_map(args.osd, "snort3-map-dest", "Destinations IPs", "dest_geo_location",
               color="#FFB020")

    p.top_metric(args.osd, "snort3-top-msg", "Top alert signature", "msg")
    p.top_metric(args.osd, "snort3-top-class", "Top alert class", "class")
    p.top_metric(args.osd, "snort3-top-source", "Top source IP", "src_addr")
    p.top_metric(args.osd, "snort3-top-country", "Top alert source country",
                 "src_geo_country")
    p.count_metric(args.osd, "snort3-events", "Events")
    p.count_metric(args.osd, "snort3-alerts", "Alerts")
    p.donut(args.osd, "snort3-proto", "Protocol", "proto")
    p.donut(args.osd, "snort3-signatures", "Alert signatures", "msg", 10)
    p.donut(args.osd, "snort3-ports", "Port destination", "dst_port", 10)
    p.donut(args.osd, "snort3-class", "Alert class", "class", 10)
    p.vega_terms_bar(args.osd, "snort3-countries", "Alert source countries",
                     "src_geo_country", 10)
    p.vega_stacked_timeline(args.osd, "snort3-priority", "Alert priority over time",
                            "priority", 5, legend_title="Priority")
    p.heatmap(args.osd, "snort3-heatmap", "Signature heatmap", "msg", 15)
    p.donut(args.osd, "snort3-action", "Action", "action", 10)
    p.donut(args.osd, "snort3-sid", "Signature ID", "sid", 10)
    p.vega_stacked_timeline(args.osd, "snort3-ips-time", "Source IPs over time",
                            "src_addr", 10, legend_title="Source IP")
    p.raw_search(args.osd, "snort3-raw", "Raw events",
                 ["timestamp", "iface", "src_addr", "dst_addr", "dst_port", "proto",
                  "sid", "msg", "class", "priority", "action"])

    layout_spec = [
        ("snort3-top-msg", 0, 0, 12, 6),
        ("snort3-top-class", 12, 0, 12, 6),
        ("snort3-top-source", 24, 0, 12, 6),
        ("snort3-top-country", 36, 0, 12, 6),
        ("snort3-events", 0, 6, 24, 7),
        ("snort3-alerts", 24, 6, 24, 7),
        ("snort3-map-sources", 0, 13, 24, 20),
        ("snort3-map-dest", 24, 13, 24, 20),
        ("snort3-proto", 0, 33, 16, 12),
        ("snort3-ports", 16, 33, 16, 12),
        ("snort3-action", 32, 33, 16, 12),
        ("snort3-signatures", 0, 45, 16, 12),
        ("snort3-class", 16, 45, 16, 12),
        ("snort3-sid", 32, 45, 16, 12),
        ("snort3-priority", 0, 57, 24, 12),
        ("snort3-heatmap", 24, 57, 24, 12),
        ("snort3-ips-time", 0, 69, 24, 12),
        ("snort3-countries", 24, 69, 24, 12),
        ("snort3-raw", 0, 81, 48, 24),
    ]
    panels = []
    references = []
    for index, (vid, x, y, w, h) in enumerate(layout_spec):
        kind = "search" if vid == "snort3-raw" else "visualization"
        panels.append({
            "id": f"panel-{index}",
            "type": kind,
            "panelIndex": str(index),
            "gridData": {"x": x, "y": y, "w": w, "h": h, "i": str(index)},
            "version": "3.0.0",
            "panelRefName": f"panel_{index}",
        })
        references.append({"name": f"panel_{index}", "type": kind, "id": vid})

    dashboard = {
        "attributes": {
            "title": "Snort3 IDS (OpenSearch)",
            "hits": 0,
            "description": "Snort3 overview: top offenders, geo maps, distributions, "
                           "priority timelines and raw alerts",
            "panelsJSON": json.dumps(panels),
            "optionsJSON": json.dumps({"useMargins": True, "syncColors": False,
                                       "hidePanelTitles": False}),
            "version": 1,
            "timeRestore": True,
            "timeFrom": "now-24h",
            "timeTo": "now",
            "refreshInterval": {"pause": False,
                                "value": args.refresh_interval_seconds * 1000},
            "kibanaSavedObjectMeta": {"searchSourceJSON": SEARCH_SOURCE},
        },
        "references": references,
    }
    p.put_object(args.osd, "dashboard", DASHBOARD_ID, dashboard)

    ntfy_url = os.environ.get(
        "NTFY_URL_SNORT3",
        os.environ.get("NTFY_URL", "http://ntfy:80/snort_alerts"),
    )
    destination = p.put_destination(args.os, ntfy_url)

    p.put_monitor(args.os, p.monitor(
        "Snort3: alert rate spike", "*", 200, 5, destination,
        throttle_minutes=15,
        message="{{ctx.results.0.hits.total.value}} Snort3 alerts in the last 5m "
                "(threshold 200)"))
    p.delete_monitor(args.os, "Snort3: engine silent (no events)")
    p.put_monitor(args.os, {
        "type": "monitor",
        "name": "Snort3: anomaly detected",
        "enabled": True,
        "schedule": {"period": {"interval": 1, "unit": "MINUTES"}},
        "inputs": [{"search": {
            "indices": [".opendistro-anomaly-results*"],
            "query": {
                "size": 0,
                "query": {"bool": {"must": [
                    {"range": {"anomaly_grade": {"gt": 0.7}}},
                    {"range": {"data_end_time": {"gte": "now-5m"}}},
                ]}},
                "aggregations": {"count": {"value_count": {"field": "_id"}}},
            },
        }}],
        "triggers": [{
            "name": "threshold",
            "severity": "1",
            "condition": {"script": {
                "source": "ctx.results[0].aggregations.count.value > 0",
                "lang": "painless",
            }},
            "actions": [{
                "name": "ntfy",
                "destination_id": destination,
                "subject_template": {"source": "Snort3: anomaly detected", "lang": "mustache"},
                "message_template": {
                    "source": "Anomaly detector found a result with grade > 0.7 "
                              "in the last 5m",
                    "lang": "mustache",
                },
                "throttle_enabled": True,
                "throttle": {"unit": "MINUTES", "value": 30},
            }],
        }],
        "ui_metadata": {"schedule": {"timezone": None,
                                     "period": {"interval": 1, "unit": "MINUTES"}}},
    })

    p.put_detector(args.os, detector())

    print(f"SUMMARY changed={p.CHANGED}")


if __name__ == "__main__":
    sys.exit(main())
