#!/usr/bin/env python3
"""Build the combined Grafana dashboard: IDS events (OpenSearch) + metrics (Prometheus)."""

import json
from pathlib import Path

OS = {"type": "grafana-opensearch-datasource", "uid": "os-ids"}
PROM = {"type": "prometheus", "uid": "prom-ids"}


def os_target(query, buckets=None, metric=None):
    return {"refId": "A", "datasource": OS, "query": query, "queryType": "lucene",
            "timeField": "alert_time", "metrics": [metric or {"id": "1", "type": "count"}],
            "bucketAggs": buckets or []}


def terms(field, size=10):
    return {"id": "3", "type": "terms", "field": field,
            "settings": {"size": str(size), "order": "desc", "orderBy": "_count", "min_doc_count": "1"}}


def histogram():
    return {"id": "2", "type": "date_histogram", "field": "alert_time",
            "settings": {"interval": "auto", "min_doc_count": "0"}}


def ppl_target(query):
    return {"refId": "A", "datasource": OS, "query": query, "queryType": "PPL",
            "format": "table"}


def geomap(pid, title, field_prefix, x, y):
    query = (f"source=snort3-* | where isnotnull({field_prefix}_latitude) "
             f"| eval latitude = {field_prefix}_latitude, longitude = {field_prefix}_longitude "
             "| stats count() as count by latitude, longitude")
    return panel(pid, "geomap", title, x, y, 12, 8,
                 [ppl_target(query)],
                 {"view": {"id": "fit", "zoom": 1, "lat": 20, "lon": 0},
                  "controls": {"showZoom": True, "mouseWheelZoom": True},
                  "basemap": {"type": "default", "name": "Basemap"},
                  "layers": [{"type": "markers", "name": title, "config": {
                      "showLegend": True,
                      "style": {"size": {"fixed": 6}, "color": {"fixed": "green"}},
                      "location": {"mode": "coords", "latitude": "latitude",
                                   "longitude": "longitude"}}}]})


def prom(expr, legend, ref="A"):
    return {"refId": ref, "datasource": PROM, "expr": expr, "legendFormat": legend}


def panel(pid, kind, title, x, y, w, h, targets, options=None):
    return {"id": pid, "type": kind, "title": title,
            "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "datasource": targets[0]["datasource"], "targets": targets,
            "options": options or {}}


def donut(pid, title, field, x, y, w=8, h=8, size=10):
    return panel(pid, "piechart", title, x, y, w, h,
                 [os_target("*", [terms(field, size)])],
                 {"pieType": "donut",
                  "legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"]}})


panels = [
    panel(1, "stat", "Alerts", 0, 0, 6, 5, [os_target("", [histogram()])],
          {"reduceOptions": {"calcs": ["sum"], "fields": ""}}),
    panel(2, "stat", "Priority 1 alerts", 6, 0, 6, 5, [os_target("priority:1", [histogram()])],
          {"reduceOptions": {"calcs": ["sum"], "fields": ""}}),
    panel(3, "stat", "Alert rate (per s)", 12, 0, 6, 5, [prom("rate(snort3_alerts_total[5m])", "alerts/s")],
          {"reduceOptions": {"calcs": ["lastNotNull"], "fields": ""}}),
    panel(4, "stat", "Drops (per s)", 18, 0, 6, 5, [prom("rate(snort3_drops_total[5m])", "drops/s")],
          {"reduceOptions": {"calcs": ["lastNotNull"], "fields": ""}}),
    donut(5, "Alert signatures", "msg", 0, 15, 8),
    donut(6, "Alert category", "class", 8, 15, 8),
    donut(7, "Severity", "priority", 16, 15, 8, 8, 5),
    donut(8, "Protocol", "proto", 0, 23, 8),
    donut(9, "Destination ports", "dst_port", 8, 23, 8),
    donut(10, "Source countries", "src_geo_country", 8, 23, 8),
    panel(11, "bargauge", "Top sources", 16, 23, 8, 8, [os_target("", [terms("src_addr")])],
          {"orientation": "horizontal", "displayMode": "gradient"}),
    panel(12, "timeseries", "Alert severity 1", 0, 31, 8, 8,
          [os_target("priority:1", [histogram()])],
          {"legend": {"displayMode": "list", "placement": "bottom"}}),
    panel(13, "timeseries", "Alert severity 2", 8, 31, 8, 8,
          [os_target("priority:2", [histogram()])],
          {"legend": {"displayMode": "list", "placement": "bottom"}}),
    panel(14, "timeseries", "Alert severity 3", 16, 31, 8, 8,
          [os_target("priority:3", [histogram()])],
          {"legend": {"displayMode": "list", "placement": "bottom"}}),
    panel(15, "heatmap", "Signature heatmap", 0, 47, 24, 9,
          [os_target("*", [terms("msg", 20), histogram()])],
          {"calculate": False}),
    panel(16, "barchart", "Source IPs over time", 0, 56, 24, 8,
          [os_target("", [terms("src_addr"), histogram()])],
          {"stacking": "normal"}),
    geomap(18, "Sources", "src_geo", 0, 5),
    geomap(19, "Destinations", "dest_geo", 12, 5),
    panel(17, "logs", "Raw events", 0, 64, 24, 10,
          [os_target("", [], {"id": "1", "type": "raw_document", "settings": {"size": "100"}})]),
]

dashboard = {
    "uid": "ids-combined",
    "title": "Snort3 IDS (OpenSearch + Prometheus)",
    "schemaVersion": 39,
    "version": 1,
    "refresh": "30s",
    "time": {"from": "now-6h", "to": "now"},
    "panels": panels,
}

out = Path(__file__).resolve().parent / "dashboards" / "ids.json"
out.write_text(json.dumps(dashboard, indent=2) + "\n")
print(f"{out} ({len(panels)} panels)")
