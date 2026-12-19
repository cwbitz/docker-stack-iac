#!/usr/bin/env python3
"""Provision the Suricata dashboard, alerting and anomaly detection.

Reuses the builders in provision_ids_dashboard.py: the profile overrides the
index pattern, field catalog and saved-object ids, then rebuilds the dashboard
with Suricata EVE field names.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import provision_ids_dashboard as p

INDEX_PATTERN = "suricata-*"
INDEX_PATTERN_ID = "suricata-alerts"
DASHBOARD_ID = "suricata-overview"
TIME_FIELD = "eve_time"

FIELD_TYPES = {
    "eve_time": "date",
    "event_type": "keyword",
    "src_ip": "ip",
    "dest_ip": "ip",
    "src_geo_country": "keyword",
    "dest_geo_country": "keyword",
    "src_geo_location": "geo_point",
    "dest_geo_location": "geo_point",
    "dest_port": "integer",
    "proto": "keyword",
    "alert.signature": "keyword",
    "alert.category": "keyword",
    "alert.signature_id": "long",
    "alert.severity": "integer",
}

SEARCH_SOURCE = json.dumps({"query": {"query": "", "language": "lucene"},
                            "filter": [], "highlightAll": True, "version": True})


def configure():
    """Point provision_ids_dashboard.py's builders at the Suricata profile."""
    p.INDEX_PATTERN = INDEX_PATTERN
    p.INDEX_PATTERN_ID = INDEX_PATTERN_ID
    p.DASHBOARD_ID = DASHBOARD_ID
    p.TIME_FIELD = TIME_FIELD
    p.FIELD_TYPES = FIELD_TYPES
    p.FIELDS = set(FIELD_TYPES)
    p.DESTINATION_NAME = os.environ.get("NTFY_DEST_SURICATA", "ntfy-suricata")
    p.CHANGED = 0


def detector():
    return {
        "name": "suricata-alert-volume",
        "description": "Suricata alert volume per signature (1-minute buckets)",
        "time_field": TIME_FIELD,
        "indices": [INDEX_PATTERN],
        "feature_attributes": [{
            "feature_name": "alert_count",
            "feature_enabled": True,
            "aggregation_query": {"alert_count": {"value_count": {"field": "_id"}}},
        }],
        "filter_query": {"query_string": {"query": "event_type:alert"}},
        "detection_interval": {"period": {"interval": 1, "unit": "Minutes"}},
        "window_delay": {"period": {"interval": 1, "unit": "Minutes"}},
        "category_field": [p.kw("alert.signature")],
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

    p.put_index_template(args.os, "ids", {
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

    p.vega_map(args.osd, "suricata-map-sources", "Sources IPs", "src_geo_location",
               p.kw("src_geo_country"))
    p.vega_map(args.osd, "suricata-map-dest", "Destinations IPs", "dest_geo_location",
               p.kw("dest_geo_country"))

    p.top_metric(args.osd, "suricata-top-signature", "Top alert signature",
                 "alert.signature", query="event_type:alert")
    p.top_metric(args.osd, "suricata-top-category", "Top alert category",
                 "alert.category", query="event_type:alert")
    p.top_metric(args.osd, "suricata-top-source", "Top source IP", "src_ip")
    p.top_metric(args.osd, "suricata-top-country", "Top country code",
                 "src_geo_country")
    p.count_metric(args.osd, "suricata-events", "Events")
    p.count_metric(args.osd, "suricata-alerts", "Alerts", query="event_type:alert")
    p.donut(args.osd, "suricata-proto", "Protocol", "proto")
    p.donut(args.osd, "suricata-signatures", "Alert signatures", "alert.signature", 10,
            query="event_type:alert")
    p.donut(args.osd, "suricata-ports", "Port destination", "dest_port", 10,
            query="event_type:alert")
    p.donut(args.osd, "suricata-category", "Alert category", "alert.category", 10,
            query="event_type:alert")
    p.vega_terms_bar(args.osd, "suricata-countries", "Countries codes",
                     "src_geo_country", 10)
    p.vega_stacked_timeline(args.osd, "suricata-severity", "Alert severity over time",
                            "alert.severity", 5, query="event_type:alert",
                            legend_title="Severity")
    p.heatmap(args.osd, "suricata-heatmap", "Signature heatmap", "alert.signature", 15,
              query="event_type:alert")
    p.donut(args.osd, "suricata-types", "Type rules", "event_type", 10)
    p.donut(args.osd, "suricata-sigid", "Signature ID", "alert.signature_id", 10,
            query="event_type:alert")
    p.vega_stacked_timeline(args.osd, "suricata-ips-time", "Source IPs over time",
                            "src_ip", 10, query="event_type:alert",
                            legend_title="Source IP")
    p.raw_search(args.osd, "suricata-raw", "Raw events",
                 ["event_type", "alert.signature", "src_ip", "dest_ip", "dest_port",
                  "proto"])

    layout_spec = [
        ("suricata-top-signature", 0, 0, 12, 6),
        ("suricata-top-category", 12, 0, 12, 6),
        ("suricata-top-source", 24, 0, 12, 6),
        ("suricata-top-country", 36, 0, 12, 6),
        ("suricata-events", 0, 6, 24, 7),
        ("suricata-alerts", 24, 6, 24, 7),
        ("suricata-map-sources", 0, 13, 24, 20),
        ("suricata-map-dest", 24, 13, 24, 20),
        ("suricata-proto", 0, 33, 16, 12),
        ("suricata-ports", 16, 33, 16, 12),
        ("suricata-types", 32, 33, 16, 12),
        ("suricata-signatures", 0, 45, 16, 12),
        ("suricata-category", 16, 45, 16, 12),
        ("suricata-sigid", 32, 45, 16, 12),
        ("suricata-severity", 0, 57, 24, 12),
        ("suricata-heatmap", 24, 57, 24, 12),
        ("suricata-ips-time", 0, 69, 24, 12),
        ("suricata-countries", 24, 69, 24, 12),
        ("suricata-raw", 0, 81, 48, 24),
    ]
    panels = []
    references = []
    for index, (vid, x, y, w, h) in enumerate(layout_spec):
        kind = "search" if vid == "suricata-raw" else "visualization"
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
            "title": "Suricata IDS",
            "hits": 0,
            "description": "Suricata overview: top offenders, geo maps, distributions, "
                           "severity timelines and raw events",
            "panelsJSON": json.dumps(panels),
            "optionsJSON": json.dumps({"useMargins": True, "syncColors": False,
                                       "hidePanelTitles": False}),
            "version": 1,
            "timeRestore": True,
            "timeFrom": p.TIME_RANGE,
            "timeTo": "now",
            "refreshInterval": {"pause": False,
                                "value": args.refresh_interval_seconds * 1000},
            "kibanaSavedObjectMeta": {"searchSourceJSON": SEARCH_SOURCE},
        },
        "references": references,
    }
    p.put_object(args.osd, "dashboard", DASHBOARD_ID, dashboard)

    ntfy_url = os.environ.get(
        "NTFY_URL_SURICATA",
        os.environ.get("NTFY_URL", "http://ntfy:80/suricata_alerts"),
    )
    destination = p.put_destination(args.os, ntfy_url)

    p.put_monitor(args.os, p.monitor(
        "Suricata: alert rate spike", "event_type:alert", 200, 5, destination,
        throttle_minutes=15,
        message="{{ctx.results.0.hits.total.value}} Suricata alerts in the last 5m "
                "(threshold 200)"))
    p.put_monitor(args.os, {
        "type": "monitor",
        "name": "Suricata: anomaly detected",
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
                "subject_template": {"source": "Suricata: anomaly detected",
                                     "lang": "mustache"},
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
