#!/usr/bin/env python3
"""Provision the OpenSearch Dashboards UI and the IDS alerting/AD layer.

Creates: index pattern, visualizations, one dashboard, alerting monitors and an
anomaly detector. Idempotent: existing objects are overwritten.

Usage: provision.py [--os http://127.0.0.1:9200] [--osd http://127.0.0.1:5601]
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

INDEX_PATTERN_ID = "ids-evE"
WORLD_ATLAS = json.loads((Path(__file__).resolve().parent / "world-atlas.json").read_text())
SEARCH_SOURCE = json.dumps({"query": {"query": "", "language": "lucene"},
                            "filter": [], "index": INDEX_PATTERN_ID})
COUNT = {"id": "1", "enabled": True, "type": "count", "schema": "metric", "params": {}}


def call(method, url, body=None, timeout=30, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/json", "osd-xsrf": "true"},
        method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"{method} {url} -> {exc.code}: {exc.read()[:300]!r}") from exc
    return payload.decode() if raw else (json.loads(payload) if payload else {})


def search_quiet(url, body):
    try:
        return call("GET", url, body)
    except Exception as exc:  # noqa: BLE001 - a missing system index means "none yet"
        if "-> 404" in str(exc):
            return {"hits": {"hits": []}}
        raise


def delete_quiet(url):
    try:
        call("DELETE", url)
    except Exception as exc:  # noqa: BLE001 - 400/404 means "already absent"
        text = str(exc)
        if "-> 400" not in text and "-> 404" not in text:
            raise


def terms(field, size=10, schema="segment", order_by="1"):
    return {"id": "2", "enabled": True, "type": "terms", "schema": schema,
            "params": {"field": field, "size": size, "order": "desc", "orderBy": order_by,
                       "otherBucket": False, "missingBucket": False}}


def date_histogram(field="eve_time", schema="segment"):
    return {"id": "3", "enabled": True, "type": "date_histogram", "schema": schema,
            "params": {"field": field, "interval": "auto", "min_doc_count": True,
                       "customInterval": "2h", "drop_partials": False}}


def vega_viz(osd, vid, title, spec):
    body = {
        "attributes": {
            "title": title,
            "visState": json.dumps({"title": title, "type": "vega",
                                    "params": {"spec": json.dumps(spec)},
                                    "aggs": [], "listeners": {}}),
            "uiStateJSON": "{}",
            "description": "",
            "version": 1,
            "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps(
                {"query": {"query": "", "language": "lucene"}, "filter": [],
                 "index": INDEX_PATTERN_ID})},
        },
        "references": [{"name": "kibanaSavedObjectMeta.searchSourceJSON.index",
                        "type": "index-pattern", "id": INDEX_PATTERN_ID}],
    }
    delete_quiet(f"{osd}/api/saved_objects/visualization/{vid}")
    call("POST", f"{osd}/api/saved_objects/visualization/{vid}?overwrite=true", body)
    print(f"vega {title}")


def viz(osd, vid, title, vis_type, params, aggs, query=""):
    search_source = json.dumps({"query": {"query": query, "language": "lucene"},
                                "filter": [], "index": INDEX_PATTERN_ID})
    body = {
        "attributes": {
            "title": title,
            "visState": json.dumps({"title": title, "type": vis_type, "params": params,
                                    "aggs": aggs, "listeners": {}}),
            "uiStateJSON": "{}",
            "description": "",
            "version": 1,
            "kibanaSavedObjectMeta": {"searchSourceJSON": search_source},
        },
        "references": [{"name": "kibanaSavedObjectMeta.searchSourceJSON.index",
                        "type": "index-pattern", "id": INDEX_PATTERN_ID}],
    }
    delete_quiet(f"{osd}/api/saved_objects/visualization/{vid}")
    call("POST", f"{osd}/api/saved_objects/visualization/{vid}?overwrite=true", body)
    print(f"viz {title}")


def donut(osd, vid, title, field, size=10):
    viz(osd, vid, title, "pie",
        {"type": "pie", "addTooltip": True, "addLegend": True, "legendPosition": "right",
         "isDonut": True, "labels": {"show": True, "values": True, "last_level": True,
                                     "vis_type": "inner"}},
        [COUNT, terms(field, size)])


def metric(osd, vid, title, field=None, size=1, query=""):
    aggs = [COUNT] if field is None else [COUNT, terms(field, size)]
    viz(osd, vid, title, "metric",
        {"type": "metric", "addTooltip": True, "addLegend": False,
         "metric": {"percentageMode": False, "useRanges": False, "colorSchema": "Green to Red",
                    "metricColorMode": "None",
                    "colorsRange": [{"from": 0, "to": 10000}],
                    "labels": {"show": True},
                    "style": {"fontSize": 48, "rotate": 0,
                              "format": {"id": "number", "params": {}}},
                    "invertColors": False},
         "labels": {"show": True}},
        aggs, query=query)


def line(osd, vid, title, query="event_type:alert"):
    viz(osd, vid, title, "histogram",
        {"type": "histogram", "grid": {"categoryLines": False},
         "categoryAxes": [{"id": "CategoryAxis-1", "type": "category",
                           "position": "bottom", "show": True,
                           "style": {}, "scale": {"type": "linear"},
                           "labels": {"show": True, "filter": True, "rotate": 0, "truncate": 100},
                           "title": {}}],
         "valueAxes": [{"id": "ValueAxis-1", "name": "LeftAxis-1", "type": "value",
                        "position": "left", "show": True, "style": {},
                        "scale": {"type": "linear", "mode": "normal"},
                        "labels": {"show": True, "rotate": 0, "filter": False, "truncate": 100},
                        "title": {"text": "Count"}}],
         "seriesParams": [{"show": True, "type": "histogram", "mode": "stacked",
                           "dataLabel": "Count", "valueAxis": "ValueAxis-1",
                           "drawWidth": 1, "pointSize": 1, "drawLinesBetweenPoints": True,
                           "showCircles": True, "interpolate": "linear"}],
         "addTooltip": True, "addLegend": True, "legendPosition": "right",
         "timeseries": True, "addTimeMarker": False, "mode": "stacked"},
        [COUNT, date_histogram(), terms("alert.severity", 5, "group")], query=query)


def heatmap(osd, vid, title):
    viz(osd, vid, title, "histogram",
        {"type": "histogram", "grid": {"categoryLines": False},
         "categoryAxes": [{"id": "CategoryAxis-1", "type": "category",
                           "position": "bottom", "show": True, "style": {},
                           "scale": {"type": "linear"},
                           "labels": {"show": True, "filter": True, "rotate": 0, "truncate": 100},
                           "title": {}}],
         "valueAxes": [{"id": "ValueAxis-1", "name": "LeftAxis-1", "type": "value",
                        "position": "left", "show": True, "style": {},
                        "scale": {"type": "linear", "mode": "normal"},
                        "labels": {"show": True, "rotate": 0, "filter": False, "truncate": 100},
                        "title": {"text": "Alerts"}}],
         "seriesParams": [{"show": True, "type": "histogram", "mode": "stacked",
                           "dataLabel": "Count", "valueAxis": "ValueAxis-1",
                           "drawWidth": 1, "pointSize": 1, "drawLinesBetweenPoints": True,
                           "showCircles": True, "interpolate": "linear"}],
         "addTooltip": True, "addLegend": True, "legendPosition": "right",
         "timeseries": True, "addTimeMarker": False, "mode": "stacked"},
        [COUNT, date_histogram(), terms("alert.signature.keyword", 15, "group")],
        query="event_type:alert")


def bar(osd, vid, title, field, size=10, stack=False):
    viz(osd, vid, title, "histogram",
        {"type": "histogram", "addTooltip": True, "addLegend": True, "legendPosition": "right",
         "scale": "linear", "mode": "stacked" if stack else "normal",
         "timeseries": stack, "addTimeMarker": False},
        [COUNT, date_histogram() if stack else terms(field, size)]
        + ([terms(field, size, "group")] if stack else []))


def table(osd, vid, title, fields):
    viz(osd, vid, title, "table",
        {"perPage": 20, "showPartialRows": False, "showMetricsAtAllLevels": False,
         "sort": {"columnIndex": None, "direction": None}, "showTotal": False,
         "totalFunc": "sum", "percentageCol": ""},
        [COUNT] + [{"id": str(10 + i), "enabled": True, "type": "terms", "schema": "bucket",
                    "params": {"field": field, "size": 5, "order": "desc", "orderBy": "1"}}
                   for i, field in enumerate(fields)])


def top_table(osd, vid, title, field):
    viz(osd, vid, title, "table",
        {"perPage": 1, "showPartialRows": False, "showMetricsAtAllLevels": False,
         "sort": {"columnIndex": None, "direction": None}, "showTotal": False,
         "totalFunc": "sum", "percentageCol": ""},
        [COUNT, {"id": "2", "enabled": True, "type": "terms", "schema": "bucket",
                 "params": {"field": field, "size": 1, "order": "desc", "orderBy": "1",
                            "otherBucket": False, "missingBucket": False}}])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--os", default="http://127.0.0.1:9200")
    parser.add_argument("--osd", default="http://127.0.0.1:5601")
    args = parser.parse_args()

    # Index pattern
    pattern = {"attributes": {"title": "suricata-*", "timeFieldName": "eve_time",
                              "fields": "[]", "fieldFormatMap": "{}"},
               "references": []}
    delete_quiet(f"{args.osd}/api/saved_objects/index-pattern/ids-evE")
    call("POST", f"{args.osd}/api/saved_objects/index-pattern/ids-evE?overwrite=true",
         {"attributes": {"title": "suricata-*", "timeFieldName": "eve_time"}})
    print("index pattern suricata-*")

    panels = []
    order = []

    def add(vid, key, w=6, h=6):
        panels.append((vid, key, w, h))
        order.append(vid)


    for vid, title, lat, lon in (
        ("ids-map-sources", "Sources map", "src_geo_latitude", "src_geo_longitude"),
        ("ids-map-dest", "Destinations map", "dest_geo_latitude", "dest_geo_longitude"),
    ):
        vega_viz(args.osd, vid, title, {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "width": "container", "height": "container",
            "projection": {"type": "mercator"},
            "layer": [
                {"data": {"values": WORLD_ATLAS,
                          "format": {"type": "topojson", "feature": "countries"}},
                 "mark": {"type": "geoshape", "fill": "#1b2430", "stroke": "#2f3d4a"}},
                {"data": {"url": {"%context%": True, "%timefield%": "eve_time",
                                  "index": "suricata-*",
                                  "body": {"size": 3000, "_source": [lat, lon]}},
                          "format": {"property": "hits.hits"}},
                 "transform": [{"flatten": ["_source"]}],
                 "mark": {"type": "circle", "color": "#7ee787", "opacity": 0.7},
                 "encoding": {
                     "longitude": {"field": f"_source.{lon}", "type": "quantitative"},
                     "latitude": {"field": f"_source.{lat}", "type": "quantitative"},
                     "size": {"value": 40}}},
            ],
        })
        add(vid, title, 24, 10)

    top_table(args.osd, "ids-top-signature", "Top signature", "alert.signature.keyword")
    add("ids-top-signature", "Top signature", 6, 4)
    top_table(args.osd, "ids-top-category", "Top category", "alert.category.keyword")
    add("ids-top-category", "Top category", 6, 4)
    top_table(args.osd, "ids-top-source", "Top source IP", "src_ip.keyword")
    add("ids-top-source", "Top source IP", 6, 4)
    top_table(args.osd, "ids-top-country", "Top country", "src_geo_country.keyword")
    add("ids-top-country", "Top country", 6, 4)
    metric(args.osd, "ids-events", "Events")
    add("ids-events", "Events", 6, 5)
    metric(args.osd, "ids-alerts", "Alerts", query="event_type:alert")
    add("ids-alerts", "Alerts", 6, 5)
    donut(args.osd, "ids-signatures", "Alert signatures", "alert.signature.keyword", 10)
    add("ids-signatures", "Alert signatures", 12, 8)
    donut(args.osd, "ids-category", "Alert category", "alert.category.keyword", 10)
    add("ids-category", "Alert category", 12, 8)
    donut(args.osd, "ids-severity", "Severity", "alert.severity", 5)
    add("ids-severity", "Severity", 8, 8)
    donut(args.osd, "ids-proto", "Protocol", "proto.keyword", 10)
    add("ids-proto", "Protocol", 8, 8)
    donut(args.osd, "ids-ports", "Destination ports", "dest_port", 10)
    add("ids-ports", "Destination ports", 8, 8)
    donut(args.osd, "ids-sources", "Top sources", "src_ip.keyword", 10)
    add("ids-sources", "Top sources", 8, 8)
    donut(args.osd, "ids-countries", "Source countries", "src_geo_country.keyword", 10)
    add("ids-countries", "Source countries", 8, 8)
    donut(args.osd, "ids-types", "Type rules", "event_type.keyword", 10)
    add("ids-types", "Type rules", 8, 8)
    donut(args.osd, "ids-sigid", "Signature ID", "alert.signature_id", 10)
    add("ids-sigid", "Signature ID", 8, 8)
    for n in (1, 2, 3):
        vega_viz(args.osd, f"ids-sev{n}", f"Alert severity {n}", {
            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
            "data": {
                "url": {"index": "suricata-*",
                        "body": {"size": 0,
                                 "query": {"query_string": {"query": f"event_type:alert AND alert.severity:{n}"}},
                                 "aggs": {"t": {"date_histogram": {
                                     "field": "eve_time", "fixed_interval": "5m",
                                     "min_doc_count": 0}}}}},
                "format": {"property": "aggregations.t.buckets"},
            },
            "mark": {"type": "bar", "color": "#73BF69"},
            "encoding": {
                "x": {"field": "key_as_string", "type": "temporal", "title": None},
                "y": {"field": "doc_count", "type": "quantitative", "title": "Count"},
            },
        })
        add(f"ids-sev{n}", f"Alert severity {n}", 16, 8)
    vega_viz(args.osd, "ids-heatmap", "Signature heatmap", {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {
            "url": {"index": "suricata-*",
                    "body": {"size": 0,
                             "query": {"query_string": {"query": "event_type:alert"}},
                             "aggs": {"t": {"date_histogram": {
                                 "field": "eve_time", "fixed_interval": "5m",
                                 "min_doc_count": 0},
                                 "aggs": {"sig": {"terms": {
                                     "field": "alert.signature.keyword", "size": 12}}}}}}},
            "format": {"property": "aggregations.t.buckets"},
        },
        "transform": [{"flatten": ["sig.buckets"]},
                      {"calculate": "datum['sig.buckets'].key", "as": "signature"}],
        "mark": {"type": "rect"},
        "encoding": {
            "x": {"field": "key_as_string", "type": "temporal", "title": None},
            "y": {"field": "signature", "type": "nominal", "title": None},
            "color": {"field": "doc_count", "type": "quantitative", "title": "Alerts"},
        },
    })
    add("ids-heatmap", "Signature heatmap", 32, 9)
    vega_viz(args.osd, "ids-ips-time", "Source IPs over time", {
        "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
        "data": {
            "url": {"%context%": True, "%timefield%": "eve_time", "index": "suricata-*",
                    "body": {"size": 0, "aggs": {
                        "t": {"date_histogram": {"field": "eve_time", "fixed_interval": "5m",
                                                 "min_doc_count": 0},
                              "aggs": {"ips": {"terms": {"field": "src_ip.keyword", "size": 8}}}}}}},
            "format": {"property": "aggregations.t.buckets"},
        },
        "transform": [{"flatten": ["ips.buckets"]},
                      {"calculate": "datum['ips.buckets'].key", "as": "ip"}],
        "mark": {"type": "bar"},
        "encoding": {
            "x": {"field": "key_as_string", "type": "temporal", "title": None},
            "y": {"field": "doc_count", "type": "quantitative", "title": "Events"},
            "color": {"field": "ip", "type": "nominal", "title": "src_ip"},
        },
    })
    add("ids-ips-time", "Source IPs over time", 32, 8)
    table(args.osd, "ids-raw", "Raw events", ["event_type.keyword", "alert.signature.keyword",
                                              "src_ip.keyword", "dest_ip.keyword", "dest_port"])
    add("ids-raw", "Raw events", 24, 9)

    # Explicit 24-column layout: every row fills the canvas, panels aligned.
    # OpenSearch Dashboards uses a 48-column grid, not 24.
    LAYOUT = {
        "ids-map-sources": (0, 0, 24, 10),
        "ids-map-dest": (24, 0, 24, 10),
        "ids-top-signature": (0, 10, 12, 5),
        "ids-top-category": (12, 10, 12, 5),
        "ids-top-source": (24, 10, 12, 5),
        "ids-top-country": (36, 10, 12, 5),
        "ids-events": (0, 15, 12, 8),
        "ids-alerts": (12, 15, 12, 8),
        "ids-signatures": (24, 15, 24, 8),
        "ids-category": (0, 23, 16, 8),
        "ids-severity": (16, 23, 16, 8),
        "ids-proto": (32, 23, 16, 8),
        "ids-ports": (0, 31, 16, 8),
        "ids-sources": (16, 31, 16, 8),
        "ids-countries": (32, 31, 16, 8),
        "ids-sev1": (0, 39, 16, 8),
        "ids-sev2": (16, 39, 16, 8),
        "ids-sev3": (32, 39, 16, 8),
        "ids-heatmap": (0, 47, 32, 9),
        "ids-types": (32, 47, 16, 9),
        "ids-sigid": (0, 56, 16, 8),
        "ids-ips-time": (16, 56, 32, 8),
        "ids-raw": (0, 64, 48, 9),
    }
    layout = []
    for index, (vid, title, _w, _h) in enumerate(panels):
        x, y, w, h = LAYOUT.get(vid, (0, 60 + index * 8, 24, 8))
        layout.append({"id": f"panel-{index}", "type": "visualization", "panelIndex": str(index),
                       "gridData": {"x": x, "y": y, "w": w, "h": h, "i": str(index)},
                       "version": "3.0.0", "panelRefName": f"panel_{index}"})

    dashboard = {
        "attributes": {
            "title": "Suricata IDS (OpenSearch)",
            "hits": 0,
            "description": "IDS overview: stats, distributions, timelines, heatmap and raw events",
            "panelsJSON": json.dumps(layout),
            "optionsJSON": json.dumps({"useMargins": True, "syncColors": False,
                                       "hidePanelTitles": False}),
            "version": 1,
            "timeRestore": True,
            "timeFrom": "now-24h",
            "timeTo": "now",
            "refreshInterval": {"pause": False, "value": 30000},
            "kibanaSavedObjectMeta": {"searchSourceJSON": SEARCH_SOURCE},
        },
        "references": [{"name": f"panel_{i}", "type": "visualization", "id": vid}
                       for i, vid in enumerate(order)],
    }
    delete_quiet(f"{args.osd}/api/saved_objects/dashboard/ids-overview")
    call("POST", f"{args.osd}/api/saved_objects/dashboard/ids-overview?overwrite=true", dashboard)
    print("dashboard Suricata IDS (OpenSearch)")

    # ---------------------------------------------------------------- alerting
    def monitor(name, must, threshold, minutes, mode="gt"):
        if mode == "eq":
            painless = (f"(ctx.results[0]?.aggregations?.count?.value ?: 0) == {threshold}")
        else:
            painless = f"ctx.results[0].aggregations.count.value > {threshold}"
        body = {
            "type": "monitor",
            "name": name,
            "enabled": True,
            "schedule": {"period": {"interval": 1, "unit": "MINUTES"}},
            "inputs": [{"search": {"indices": ["suricata-*"], "query": {
                "size": 0,
                "query": {"bool": {"must": [
                    {"query_string": {"query": must}},
                    {"range": {"eve_time": {"gte": f"now-{minutes}m"}}},
                ]}},
                "aggregations": {"count": {"value_count": {"field": "_id"}}}}}}],
            "triggers": [{"name": "threshold", "severity": "1",
                          "condition": {"script": {"source": painless, "lang": "painless"}},
                          "actions": []}],
            "ui_metadata": {"schedule": {"timezone": None,
                                         "period": {"interval": 1, "unit": "MINUTES"}}},
        }
        existing = search_quiet(f"{args.os}/_plugins/_alerting/monitors/_search",
                                {"query": {"match_all": {}}, "size": 200})
        for hit in existing.get("hits", {}).get("hits", []):
            if hit.get("_source", {}).get("name") == name:
                delete_quiet(f"{args.os}/_plugins/_alerting/monitors/{hit['_id']}")
        call("POST", f"{args.os}/_plugins/_alerting/monitors", body)
        print(f"monitor {name}")

    monitor("IDS: alert rate spike", "event_type:alert", 200, 5)
    monitor("IDS: engine silent (no events)", "*", 0, 10, mode="eq")

    # ------------------------------------------------------- anomaly detection
    detector = {
        "name": "ids-alert-volume",
        "description": "Alert volume per signature (1-minute buckets)",
        "time_field": "eve_time",
        "indices": ["suricata-*"],
        "feature_attributes": [{
            "feature_name": "alert_count",
            "feature_enabled": True,
            "aggregation_query": {"alert_count": {"value_count": {"field": "_id"}}},
        }],
        "filter_query": {"query_string": {"query": "event_type:alert"}},
        "detection_interval": {"period": {"interval": 1, "unit": "Minutes"}},
        "window_delay": {"period": {"interval": 1, "unit": "Minutes"}},
        "category_field": ["alert.signature.keyword"],
        "shingle_size": 8,
    }
    existing = search_quiet(f"{args.os}/_plugins/_anomaly_detection/detectors/_search",
                            {"query": {"match_all": {}}, "size": 200})
    for hit in existing.get("hits", {}).get("hits", []):
        detector_name = hit.get("_source", {}).get("name")
        if detector_name == "ids-alert-volume":
            delete_quiet(f"{args.os}/_plugins/_anomaly_detection/detectors/{hit['_id']}")
    existing = search_quiet(f"{args.os}/_plugins/_anomaly_detection/detectors/_search",
                            {"query": {"match_all": {}}, "size": 200})
    found = None
    for hit in existing.get("hits", {}).get("hits", []):
        if hit.get("_source", {}).get("name") == "ids-alert-volume":
            found = hit["_id"]
    if found:
        detector_id = found
    else:
        result = call("POST", f"{args.os}/_plugins/_anomaly_detection/detectors", detector)
        detector_id = result.get("_id", "ids-alert-volume")
    call("POST", f"{args.os}/_plugins/_anomaly_detection/detectors/{detector_id}/_start")
    print(f"anomaly detector {detector_id} started")


if __name__ == "__main__":
    sys.exit(main())
