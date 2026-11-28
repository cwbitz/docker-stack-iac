#!/usr/bin/env python3
"""Provision the OpenSearch Dashboards UI and the IDS alerting/AD layer.

Creates: index template, index pattern, visualizations, one dashboard, one raw
event saved search, alerting monitors and an anomaly detector. Idempotent:
existing objects are overwritten.

Usage: provision.py [--os http://127.0.0.1:9200] [--osd http://127.0.0.1:5601]
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

INDEX_PATTERN_ID = "ids-evE"
INDEX_PATTERN = "suricata-*"
DASHBOARD_ID = "ids-overview"
TIME_FIELD = "eve_time"
SEARCH_SOURCE = json.dumps({"query": {"query": "", "language": "lucene"},
                            "filter": [], "index": INDEX_PATTERN_ID})
COUNT = {"id": "1", "enabled": True, "type": "count", "schema": "metric", "params": {}}
FIELDS = set()
CHANGED = 0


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


def kw(name):
    """Address a string field through its keyword sub-field when one exists."""
    return f"{name}.keyword" if f"{name}.keyword" in FIELDS else name


def same(desired, current):
    """True when every value in `desired` is present (and equal) in `current`."""
    if isinstance(desired, dict):
        return isinstance(current, dict) and all(
            key in current and same(value, current[key]) for key, value in desired.items())
    if isinstance(desired, list):
        return (isinstance(current, list) and len(desired) == len(current)
                and all(same(value, current[index]) for index, value in enumerate(desired)))
    return desired == current


def values_at(node, *path):
    """Return every value found at a key path, descending into lists."""
    if not path:
        return [node]
    if isinstance(node, dict) and path[0] in node:
        return values_at(node[path[0]], *path[1:])
    if isinstance(node, list):
        return [value for item in node for value in values_at(item, *path)]
    return []


def index_fields(osd, pattern, attempts=10, delay=3):
    """List the pattern's fields, waiting for the first index to exist."""
    for attempt in range(attempts):
        try:
            return call("GET",
                        f"{osd}/api/index_patterns/_fields_for_wildcard?pattern={pattern}")
        except Exception as exc:  # noqa: BLE001 - no index matches until data arrives
            if "-> 404" not in str(exc):
                raise
            if attempt == attempts - 1:
                return {"fields": []}
            time.sleep(delay)


def put_object(osd, kind, oid, body):
    """Write a saved object only when it differs from the stored one."""
    global CHANGED
    url = f"{osd}/api/saved_objects/{kind}/{oid}"
    stored = None
    try:
        stored = call("GET", url)
    except Exception as exc:  # noqa: BLE001 - 404 means "not created yet"
        if "-> 404" not in str(exc):
            raise
    if (stored is not None
            and same(body.get("attributes", {}), stored.get("attributes", {}))
            and same(body.get("references", []), stored.get("references", []))):
        print(f"unchanged {kind} {oid}")
        return
    call("POST", f"{url}?overwrite=true", body)
    CHANGED += 1
    print(f"changed {kind} {oid}")


def put_index_template(os, name, body):
    global CHANGED
    stored = None
    try:
        stored = call("GET", f"{os}/_index_template/{name}")
    except Exception as exc:  # noqa: BLE001 - 404 means "not created yet"
        if "-> 404" not in str(exc):
            raise
    templates = (stored or {}).get("index_templates", [])
    current = next((entry.get("index_template", {}) for entry in templates
                    if entry.get("name") == name), None)
    if current is not None and same(body, current):
        print(f"unchanged index template {name}")
        return
    call("PUT", f"{os}/_index_template/{name}", body)
    CHANGED += 1
    print(f"changed index template {name}")


def terms(field, size=10, schema="segment", order_by="1", order="desc", label=""):
    params = {"field": field, "size": size, "order": order, "orderBy": order_by,
              "otherBucket": False, "missingBucket": False}
    if label:
        params["customLabel"] = label
    return {"id": "2", "enabled": True, "type": "terms", "schema": schema, "params": params}


def date_histogram(field=TIME_FIELD, schema="segment"):
    return {"id": "3", "enabled": True, "type": "date_histogram", "schema": schema,
            "params": {"field": field, "interval": "auto", "min_doc_count": 1,
                       "drop_partials": False, "timeRange": {"from": "now-24h",
                                                            "to": "now"},
                       "useNormalizedOpenSearchInterval": True,
                       "scaleMetricValues": False, "extended_bounds": {}}}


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
    put_object(osd, "visualization", vid, body)


def count_metric(osd, vid, title, query=""):
    """Single-value tile showing a document count."""
    viz(osd, vid, title, "metric",
        {"type": "metric", "addTooltip": True, "addLegend": False,
         "metric": {"percentageMode": False, "useRanges": False,
                    "colorSchema": "Green to Red", "metricColorMode": "None",
                    "colorsRange": [{"from": 0, "to": 1}],
                    "labels": {"show": False},
                    "style": {"fontSize": 48, "rotate": 0,
                              "format": {"id": "number", "params": {}}},
                    "invertColors": False},
         "labels": {"show": False}},
        [COUNT], query=query)


def top_metric(osd, vid, title, field_name, query=""):
    """Single-value tile showing the most frequent value of a field."""
    agg = [terms(kw(field_name), 1, order_by="_count"),
           {"id": "3", "enabled": True, "type": "top_hits", "schema": "metric",
            "params": {"field": kw(field_name), "aggregate": "concat", "size": 1,
                       "sortField": TIME_FIELD, "sortOrder": "desc"}}]
    viz(osd, vid, title, "metric",
        {"type": "metric", "addTooltip": True, "addLegend": False,
         "metric": {"percentageMode": False, "useRanges": False,
                    "colorSchema": "Green to Red", "metricColorMode": "None",
                    "colorsRange": [{"from": 0, "to": 1}],
                    "labels": {"show": False},
                    "style": {"fontSize": 18, "rotate": 0,
                              "format": {"id": "string", "params": {}}},
                    "invertColors": False},
         "labels": {"show": False}},
        agg, query=query)


def donut(osd, vid, title, field, size=10, query=""):
    viz(osd, vid, title, "pie",
        {"type": "pie", "addTooltip": True, "addLegend": True, "legendPosition": "right",
         "isDonut": True,
         "labels": {"show": True, "values": True, "last_level": True, "truncate": 100}},
        [COUNT, terms(kw(field), size)], query=query)


def bar(osd, vid, title, field, size=10, query=""):
    viz(osd, vid, title, "histogram",
        {"type": "histogram", "grid": {"categoryLines": False},
         "categoryAxes": [{"id": "CategoryAxis-1", "type": "category",
                           "position": "bottom", "show": True, "style": {},
                           "scale": {"type": "linear"},
                           "labels": {"show": True, "filter": True, "rotate": 0,
                                      "truncate": 100},
                           "title": {}}],
         "valueAxes": [{"id": "ValueAxis-1", "name": "LeftAxis-1", "type": "value",
                        "position": "left", "show": True, "style": {},
                        "scale": {"type": "linear", "mode": "normal"},
                        "labels": {"show": True, "rotate": 0, "filter": False,
                                   "truncate": 100},
                        "title": {"text": "Count"}}],
         "seriesParams": [{"show": True, "type": "histogram", "mode": "normal",
                           "data": {"label": "Count", "id": "1"},
                           "valueAxis": "ValueAxis-1", "drawWidth": 1,
                           "drawLinesBetweenPoints": True, "showCircles": False}],
         "addTooltip": True, "addLegend": False, "legendPosition": "right",
         "times": [], "addTimeMarker": False, "labels": {"show": True}},
        [COUNT, terms(kw(field), size, label="Country")], query=query)


def area(osd, vid, title, query):
    viz(osd, vid, title, "area",
        {"type": "area", "grid": {"categoryLines": False},
         "categoryAxes": [{"id": "CategoryAxis-1", "type": "category",
                           "position": "bottom", "show": True, "style": {},
                           "scale": {"type": "linear"},
                           "labels": {"show": True, "filter": True, "rotate": 0,
                                      "truncate": 100},
                           "title": {}}],
         "valueAxes": [{"id": "ValueAxis-1", "name": "LeftAxis-1", "type": "value",
                        "position": "left", "show": True, "style": {},
                        "scale": {"type": "linear", "mode": "normal"},
                        "labels": {"show": True, "rotate": 0, "filter": False,
                                   "truncate": 100},
                        "title": {"text": "Alerts"}}],
         "seriesParams": [{"show": True, "type": "area", "mode": "normal",
                           "data": {"label": "Count", "id": "1"},
                           "valueAxis": "ValueAxis-1", "drawWidth": 1,
                           "drawLinesBetweenPoints": True, "interpolate": "linear",
                           "showCircles": False}],
         "addTooltip": True, "addLegend": False, "legendPosition": "right",
         "times": [], "addTimeMarker": False, "labels": {"show": False}},
        [COUNT, date_histogram()], query=query)


def stacked_timeline(osd, vid, title, field, size=10, query=""):
    viz(osd, vid, title, "histogram",
        {"type": "histogram", "grid": {"categoryLines": False},
         "categoryAxes": [{"id": "CategoryAxis-1", "type": "category",
                           "position": "bottom", "show": True, "style": {},
                           "scale": {"type": "linear"},
                           "labels": {"show": True, "filter": True, "rotate": 0,
                                      "truncate": 100},
                           "title": {}}],
         "valueAxes": [{"id": "ValueAxis-1", "name": "LeftAxis-1", "type": "value",
                        "position": "left", "show": True, "style": {},
                        "scale": {"type": "linear", "mode": "normal"},
                        "labels": {"show": True, "rotate": 0, "filter": False,
                                   "truncate": 100},
                        "title": {"text": "Alerts"}}],
         "seriesParams": [{"show": True, "type": "histogram", "mode": "stacked",
                           "data": {"label": "Count", "id": "1"},
                           "valueAxis": "ValueAxis-1", "drawWidth": 1,
                           "drawLinesBetweenPoints": True, "showCircles": False}],
         "addTooltip": True, "addLegend": True, "legendPosition": "right",
         "times": [], "addTimeMarker": False, "labels": {"show": False},
         "mode": "stacked"},
        [COUNT, date_histogram(), terms(kw(field), size, "group")], query=query)


def heatmap(osd, vid, title, field, size=15, query=""):
    viz(osd, vid, title, "heatmap",
        {"type": "heatmap", "addTooltip": True, "addLegend": True, "enableHover": True,
         "legendPosition": "right", "times": [], "colorsNumber": 10,
         "colorSchema": "Reds", "setColorRange": False, "colorsRange": [],
         "invertColors": False, "percentageMode": False,
         "valueAxes": [{"id": "ValueAxis-1", "type": "value", "show": False,
                        "scale": {"type": "linear", "defaultYExtents": False},
                        "labels": {"show": False, "rotate": 0, "color": "#555",
                                   "overwriteColor": False}}]},
        [COUNT, terms(kw(field), size, "group"), date_histogram()], query=query)


def monitor(name, must, threshold, minutes, destination="", mode="gt"):
    painless = (f"(ctx.results[0]?.aggregations?.count?.value ?: 0) == {threshold}"
                if mode == "eq"
                else f"ctx.results[0].aggregations.count.value > {threshold}")
    return {
        "type": "monitor",
        "name": name,
        "enabled": True,
        "schedule": {"period": {"interval": 1, "unit": "MINUTES"}},
        "inputs": [{"search": {"indices": [INDEX_PATTERN], "query": {
            "size": 0,
            "query": {"bool": {"must": [
                {"query_string": {"query": must}},
                {"range": {"eve_time": {"gte": f"now-{minutes}m"}}},
            ]}},
            "aggregations": {"count": {"value_count": {"field": "_id"}}}}}}],
        "triggers": [{"name": "threshold", "severity": "1",
                      "condition": {"script": {"source": painless, "lang": "painless"}},
                      "actions": ([{"name": "ntfy", "destination_id": destination,
                                    "subject_template": {"source": name, "lang": "mustache"},
                                    "message_template": {"source": name, "lang": "mustache"}}]
                                  if destination else [])}],
        "ui_metadata": {"schedule": {"timezone": None,
                                     "period": {"interval": 1, "unit": "MINUTES"}}},
    }


def trigger_body(trigger):
    """Unwrap the type-named wrapper the alerting API stores a trigger under."""
    if isinstance(trigger, dict) and len(trigger) == 1:
        only = next(iter(trigger.values()))
        if isinstance(only, dict):
            return only
    return trigger or {}


def monitor_signature(body):
    triggers = [trigger_body(trigger) for trigger in (body.get("triggers") or [{}])]
    search = (body.get("inputs") or [{}])[0].get("search") or {}
    return {
        "name": body.get("name"),
        "enabled": body.get("enabled"),
        "schedule": body.get("schedule"),
        "indices": sorted(search.get("indices") or []),
        "lucene": values_at(search, "query_string", "query"),
        "windows": values_at(search, "range"),
        "scripts": [((trigger.get("condition") or {}).get("script") or {}).get("source", "")
                    for trigger in triggers],
        "destinations": sorted(action.get("destination_id", "")
                               for trigger in triggers
                               for action in (trigger.get("actions") or [])),
    }


def find_destination(os):
    """Return the existing ntfy destination id, whichever plugin owns it."""
    try:
        configs = call("GET", f"{os}/_plugins/_notifications/configs")
    except Exception:  # noqa: BLE001 - the notifications plugin is optional
        configs = {}
    for entry in configs.get("config_list", []):
        if (entry.get("config") or {}).get("name") == "ntfy-ids":
            return entry.get("config_id", "")
    hits = search_quiet(f"{os}/_plugins/_alerting/destinations/_search",
                        {"query": {"match_all": {}}, "size": 100}
                        ).get("hits", {}).get("hits", [])
    for hit in hits:
        if hit.get("_source", {}).get("name") == "ntfy-ids":
            return hit["_id"]
    return ""


def put_monitor(os, body):
    global CHANGED
    hits = search_quiet(f"{os}/_plugins/_alerting/monitors/_search",
                        {"query": {"match_all": {}}, "size": 200}
                        ).get("hits", {}).get("hits", [])
    current = next((hit for hit in hits
                    if hit.get("_source", {}).get("name") == body["name"]), None)
    if current is not None and same(monitor_signature(body),
                                    monitor_signature(current.get("_source", {}))):
        print(f"unchanged monitor {body['name']}")
        return
    if current is None:
        call("POST", f"{os}/_plugins/_alerting/monitors", body)
    else:
        call("PUT", f"{os}/_plugins/_alerting/monitors/{current['_id']}", body)
    CHANGED += 1
    print(f"changed monitor {body['name']}")


def detector():
    return {
        "name": "ids-alert-volume",
        "description": "Alert volume per signature (1-minute buckets)",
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
        "category_field": [kw("alert.signature")],
        "shingle_size": 8,
    }


def detector_signature(body):
    features = [(feature.get("feature_name"), feature.get("feature_enabled"),
                 feature.get("aggregation_query"))
                for feature in body.get("feature_attributes") or []]
    return {
        "name": body.get("name"),
        "time_field": body.get("time_field"),
        "indices": sorted(body.get("indices") or []),
        "features": features,
        "detection_interval": body.get("detection_interval"),
        "window_delay": body.get("window_delay"),
        "category_field": body.get("category_field"),
        "shingle_size": body.get("shingle_size"),
        "filter": values_at(body.get("filter_query") or {}, "query_string", "query"),
    }


def put_detector(os, body):
    global CHANGED
    hits = search_quiet(f"{os}/_plugins/_anomaly_detection/detectors/_search",
                        {"query": {"match_all": {}}, "size": 200}
                        ).get("hits", {}).get("hits", [])
    current = next((hit for hit in hits
                    if hit.get("_source", {}).get("name") == body["name"]), None)
    if current is not None and same(detector_signature(body),
                                    detector_signature(current.get("_source", {}))):
        profile = call("GET",
                       f"{os}/_plugins/_anomaly_detection/detectors/{current['_id']}/_profile")
        if (profile.get("state") or "") in ("RUNNING", "INIT"):
            print(f"unchanged detector {body['name']}")
            return
        call("POST", f"{os}/_plugins/_anomaly_detection/detectors/{current['_id']}/_start")
        CHANGED += 1
        print(f"started detector {body['name']}")
        return
    if current is not None:
        delete_quiet(f"{os}/_plugins/_anomaly_detection/detectors/{current['_id']}")
    try:
        created = call("POST", f"{os}/_plugins/_anomaly_detection/detectors", body)
    except Exception as exc:  # noqa: BLE001 - no index yet means no detector
        print(f"detector skipped: {exc}")
        return
    call("POST", f"{os}/_plugins/_anomaly_detection/detectors/"
                 f"{created.get('_id', '')}/_start")
    CHANGED += 1
    print(f"changed detector {body['name']}")


def raw_search(osd, sid, title, columns):
    body = {
        "attributes": {
            "title": title,
            "description": "",
            "hits": 0,
            "columns": columns,
            "sort": [[TIME_FIELD, "desc"]],
            "version": 1,
            "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps({
                "highlightAll": True, "version": True,
                "query": {"language": "lucene", "query": ""}, "filter": [],
                "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index"})},
        },
        "references": [{"name": "kibanaSavedObjectMeta.searchSourceJSON.index",
                        "type": "index-pattern", "id": INDEX_PATTERN_ID}],
    }
    put_object(osd, "search", sid, body)


def main():
    global CHANGED
    parser = argparse.ArgumentParser()
    parser.add_argument("--os", default=os.environ.get("OPENSEARCH_URL", "http://127.0.0.1:9200"))
    parser.add_argument("--osd", default=os.environ.get("OPENSEARCH_DASHBOARDS_URL",
                                                        "http://127.0.0.1:5601"))
    args = parser.parse_args()

    put_index_template(args.os, "ids", {
        "index_patterns": [INDEX_PATTERN],
        "priority": 500,
        "template": {
            "settings": {"index": {"codec": "best_compression"}},
            "mappings": {
                "dynamic_templates": [{"strings": {
                    "match_mapping_type": "string",
                    "mapping": {"type": "keyword", "ignore_above": 1024}}}],
                "properties": {
                    "eve_time": {"type": "date"},
                    "src_geo_location": {"type": "geo_point"},
                    "dest_geo_location": {"type": "geo_point"},
                    "src_ip": {"type": "ip"},
                    "dest_ip": {"type": "ip"},
                    "dest_port": {"type": "integer"},
                    "alert.severity": {"type": "integer"},
                },
            },
        },
    })

    pattern_fields = index_fields(args.osd, INDEX_PATTERN)
    FIELDS.update(f["name"] for f in pattern_fields.get("fields", []))
    put_object(args.osd, "index-pattern", INDEX_PATTERN_ID,
               {"attributes": {"title": INDEX_PATTERN, "timeFieldName": TIME_FIELD,
                               "fields": json.dumps(pattern_fields.get("fields", []))}})

    def map_payload(vid, title, geo_field):
        payload = json.loads(
            (Path(__file__).resolve().parent / "osd-map-sources.json").read_text())
        layer_list = json.loads(payload["attributes"]["layerList"])
        layer_list[1]["source"]["geoFieldName"] = geo_field
        layer_list[1]["name"] = title
        map_state = json.loads(payload["attributes"]["mapState"])
        map_state["timeRange"] = {"from": "now-24h", "to": "now"}
        attributes = dict(payload["attributes"], title=title,
                          layerList=json.dumps(layer_list),
                          mapState=json.dumps(map_state))
        put_object(args.osd, "map", vid,
                   {"attributes": attributes, "references": payload.get("references", [])})

    map_payload("ids-map-sources", "Sources IPs", "src_geo_location")
    map_payload("ids-map-dest", "Destinations IPs", "dest_geo_location")

    top_metric(args.osd, "ids-top-signature", "Top alert signature",
               "alert.signature", query="event_type:alert")
    top_metric(args.osd, "ids-top-category", "Top alert category",
               "alert.category", query="event_type:alert")
    top_metric(args.osd, "ids-top-source", "Top source IP", "src_ip")
    top_metric(args.osd, "ids-top-country", "Top country code", "src_geo_country")
    count_metric(args.osd, "ids-events", "Events")
    count_metric(args.osd, "ids-alerts", "Alerts", query="event_type:alert")
    donut(args.osd, "ids-proto", "Protocol", "proto")
    donut(args.osd, "ids-signatures", "Alert signatures", "alert.signature", 10,
          query="event_type:alert")
    donut(args.osd, "ids-ports", "Port destination", "dest_port", 10,
          query="event_type:alert")
    donut(args.osd, "ids-category", "Alert category", "alert.category", 10,
          query="event_type:alert")
    bar(args.osd, "ids-countries", "Countries codes", "src_geo_country", 10)
    for severity in (1, 2, 3):
        area(args.osd, f"ids-sev{severity}", f"Alert severity {severity}",
             f"event_type:alert AND alert.severity:{severity}")
    heatmap(args.osd, "ids-heatmap", "Signature heatmap", "alert.signature", 15,
            query="event_type:alert")
    donut(args.osd, "ids-types", "Type rules", "event_type", 10)
    donut(args.osd, "ids-sigid", "Signature ID", "alert.signature_id", 10,
          query="event_type:alert")
    stacked_timeline(args.osd, "ids-ips-time", "Source IPs over time", "src_ip", 10,
                     query="event_type:alert")
    raw_search(args.osd, "ids-raw", "Raw events",
               ["event_type", "alert.signature", "src_ip", "dest_ip", "dest_port", "proto"])
    delete_quiet(f"{args.osd}/api/saved_objects/visualization/ids-raw")

    layout_spec = [
        ("ids-top-signature", 0, 0, 12, 4),
        ("ids-top-category", 12, 0, 12, 4),
        ("ids-top-source", 24, 0, 12, 4),
        ("ids-top-country", 36, 0, 12, 4),
        ("ids-events", 0, 4, 24, 4),
        ("ids-alerts", 24, 4, 24, 4),
        ("ids-map-sources", 0, 8, 24, 13),
        ("ids-map-dest", 24, 8, 24, 13),
        ("ids-proto", 0, 21, 16, 8),
        ("ids-signatures", 16, 21, 16, 8),
        ("ids-ports", 32, 21, 16, 8),
        ("ids-category", 0, 29, 24, 8),
        ("ids-countries", 24, 29, 24, 8),
        ("ids-sev1", 0, 37, 16, 8),
        ("ids-sev2", 16, 37, 16, 8),
        ("ids-sev3", 32, 37, 16, 8),
        ("ids-heatmap", 0, 45, 32, 9),
        ("ids-types", 32, 45, 16, 9),
        ("ids-sigid", 0, 54, 16, 8),
        ("ids-ips-time", 16, 54, 32, 8),
        ("ids-raw", 0, 62, 48, 10),
    ]
    panels = []
    references = []
    for index, (vid, x, y, w, h) in enumerate(layout_spec):
        kind = "map" if vid.startswith("ids-map") else (
            "search" if vid == "ids-raw" else "visualization")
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
            "title": "Suricata IDS (OpenSearch)",
            "hits": 0,
            "description": "IDS overview: top offenders, geo maps, distributions, "
                           "severity timelines and raw events",
            "panelsJSON": json.dumps(panels),
            "optionsJSON": json.dumps({"useMargins": True, "syncColors": False,
                                       "hidePanelTitles": False}),
            "version": 1,
            "timeRestore": True,
            "timeFrom": "now-24h",
            "timeTo": "now",
            "refreshInterval": {"pause": False, "value": 30000},
            "kibanaSavedObjectMeta": {"searchSourceJSON": SEARCH_SOURCE},
        },
        "references": references,
    }
    put_object(args.osd, "dashboard", DASHBOARD_ID, dashboard)

    # ---------------------------------------------------------------- alerting
    ntfy_url = os.environ.get("NTFY_URL", "http://ntfy:80/grafana_alerts")
    destination = find_destination(args.os)
    if destination == "":
        try:
            created = call("POST", f"{args.os}/_plugins/_notifications/configs", {
                "config": {"name": "ntfy-ids", "config_type": "webhook",
                           "webhook": {"url": ntfy_url, "method": "POST",
                                       "header_params": {"Title": "IDS alert"}}}})
            destination = created.get("config_id", "")
            CHANGED += 1
        except Exception:
            pass
    if destination == "":
        try:
            created = call("POST", f"{args.os}/_plugins/_alerting/destinations", {
                "name": "ntfy-ids", "type": "custom_webhook",
                "custom_webhook": {"url": ntfy_url, "method": "POST",
                                   "header_params": {"Title": "IDS alert",
                                                     "Tags": "rotating_light"}},
            })
            destination = created.get("_id", "")
            CHANGED += 1
        except Exception:  # noqa: BLE001 - OpenSearch 3 moved destinations to Notifications
            destination = ""

    put_monitor(args.os, monitor("IDS: alert rate spike", "event_type:alert", 200, 5,
                                 destination))
    put_monitor(args.os, monitor("IDS: engine silent (no events)", "*", 0, 10,
                                 destination, mode="eq"))

    # ------------------------------------------------------- anomaly detection
    put_detector(args.os, detector())

    print(f"SUMMARY changed={CHANGED}")


if __name__ == "__main__":
    sys.exit(main())
