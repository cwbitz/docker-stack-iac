#!/usr/bin/env python3
"""Shared builders for OpenSearch Dashboards and alerting/AD provisioning.

The engine profile (index pattern, field catalog, saved-object ids and
destination) is set by the calling profile before these builders run.
"""

import argparse
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

INDEX_PATTERN_ID = ""
INDEX_PATTERN = ""
DASHBOARD_ID = ""
TIME_FIELD = "eve_time"
TIME_RANGE = "now-7d"
WORLD_COUNTRIES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "world-countries.geojson")
COUNT = {"id": "1", "enabled": True, "type": "count", "schema": "metric", "params": {}}
FIELDS = set()
CHANGED = 0

FIELD_TYPES = {}
FIELD_TYPE_NAMES = {"date": "date", "keyword": "string", "ip": "ip",
                    "geo_point": "geo_point", "integer": "number", "long": "number",
                    "double": "number"}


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


def catalog_fields():
    """The dashboard's field set, described from the index template mapping."""
    return [{"name": name, "type": FIELD_TYPE_NAMES[es_type], "esTypes": [es_type],
             "count": 0, "scripted": False, "searchable": True,
             "aggregatable": True, "readFromDocValues": True}
            for name, es_type in FIELD_TYPES.items()]


def pattern_fields(live_fields):
    """The stored pattern fields: the catalog, overlaid with the live mapping."""
    by_name = {field["name"]: field for field in catalog_fields()}
    by_name.update({field["name"]: field for field in live_fields if field.get("name")})
    return [by_name[name] for name in sorted(by_name)]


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


def ensure_single_node_replicas(os):
    """Keep every index replica-free: a single node cannot allocate a replica."""
    global CHANGED
    current = call("GET", f"{os}/_settings?filter_path=**.number_of_replicas")
    stale = sorted(
        name for name, body in (current or {}).items()
        if (body.get("settings", {}).get("index", {}).get("number_of_replicas", "0")
            != "0"))
    if not stale:
        print("unchanged index replicas")
        return
    call("PUT", f"{os}/*/_settings?expand_wildcards=all",
         {"index": {"number_of_replicas": 0}})
    CHANGED += 1
    print(f"changed index replicas ({len(stale)}): {', '.join(stale)}")


def terms(field, size=10, schema="segment", order_by="1", order="desc", label=""):
    params = {"field": field, "size": size, "order": order, "orderBy": order_by,
              "otherBucket": False, "missingBucket": False}
    if label:
        params["customLabel"] = label
    return {"id": "2", "enabled": True, "type": "terms", "schema": schema, "params": params}


def date_histogram(field=None, schema="segment"):
    field = field or TIME_FIELD
    return {"id": "3", "enabled": True, "type": "date_histogram", "schema": schema,
            "params": {"field": field, "interval": "auto", "min_doc_count": 1,
                       "drop_partials": False, "timeRange": {"from": TIME_RANGE,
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
         "labels": {"show": True, "values": True, "last_level": True,
                    "truncate": 100, "fontSize": "9px"}},
        [COUNT, terms(kw(field), size)], query=query)


def vega_terms_bar(osd, vid, title, field, size=10):
    """Single-series bar chart with a per-bar hover highlight."""
    spec = {
        "$schema": "https://vega.github.io/schema/vega/v5.json",
        "padding": 5,
        "data": [{
            "name": "table",
            "url": {"index": INDEX_PATTERN, "%context%": True,
                    "%timefield%": TIME_FIELD,
                    "body": {"size": 0, "aggs": {"groups": {
                        "terms": {"field": field, "size": size}}}}},
            "format": {"property": "aggregations.groups.buckets"},
        }, {
            "name": "stats",
            "source": "table",
            "transform": [{"type": "aggregate", "fields": ["doc_count"],
                           "ops": ["max"], "as": ["max_count"]}],
        }],
        "scales": [
            {"name": "x", "type": "band", "domain": {"data": "table", "field": "key"},
             "range": "width", "paddingInner": 0.2, "paddingOuter": 0.1},
            {"name": "y", "type": "linear",
             "domain": {"signal": "yDomain"},
             "range": "height", "nice": True, "zero": True},
        ],
        "axes": [
            {"orient": "bottom", "scale": "x", "title": "Country"},
            {"orient": "left", "scale": "y", "title": "Count"},
        ],
        "signals": [{"name": "hovered", "value": None, "on": [
            {"events": "rect:mouseover", "update": "datum.key"},
            {"events": "rect:mouseout", "update": "null"},
        ]},
            {"name": "yDomain",
             "update": "[0, length(data('table')) ? data('stats')[0].max_count : 1]"},
        ],
        "marks": [
            {"type": "rect", "from": {"data": "table"}, "encode": {
                "enter": {"x": {"scale": "x", "field": "key"},
                          "width": {"scale": "x", "band": 1},
                          "y": {"scale": "y", "field": "doc_count"},
                          "y2": {"scale": "y", "value": 0},
                          "fill": {"value": "#7EE787"}},
                "update": {
                    "opacity": [{"test": "datum.key === hovered", "value": 1},
                                {"value": 0.45}],
                    "tooltip": {"signal":
                                "{'Country': datum.key, 'Events': datum.doc_count}"},
                },
            }},
            {"type": "text", "from": {"data": "table"}, "interactive": False,
             "encode": {
                "enter": {"x": {"scale": "x", "field": "key", "band": 0.5},
                          "y": {"scale": "y", "field": "doc_count", "offset": -4},
                          "text": {"field": "doc_count"},
                          "align": {"value": "center"},
                          "baseline": {"value": "bottom"},
                          "fill": {"value": "#DDDDDD"},
                          "fontSize": {"value": 11}},
                "update": {"opacity": [
                    {"test": "datum.key === hovered", "value": 1},
                    {"value": 0.65}]},
            }},
        ],
    }
    vega_vis(osd, vid, title, spec)


def vega_stacked_timeline(osd, vid, title, field, size=10, query="",
                          legend_title=""):
    """Stacked 30-minute timeline with a per-segment hover highlight."""
    spec = {
        "$schema": "https://vega.github.io/schema/vega/v5.json",
        "padding": 5,
        "data": [{
            "name": "table",
            "url": {"index": INDEX_PATTERN,
                    "body": {
                        "size": 0,
                        "query": {"bool": {"must": (
                            ([{"query_string": {"query": query}}] if query else [])
                            + [{"range": {TIME_FIELD: {"%timefilter%": True}}}]
                        )}},
                        "aggs": {"groups": {
                            "terms": {"field": field, "size": size},
                            "aggs": {"time": {
                                "date_histogram": {"field": TIME_FIELD,
                                                   "fixed_interval": "30m",
                                                   "min_doc_count": 1},
                            }},
                        }},
                    }},
            "format": {"property": "aggregations.groups.buckets"},
            "transform": [
                {"type": "flatten", "fields": ["time.buckets"],
                 "as": ["time_bucket"]},
                {"type": "formula", "as": "time", "expr": "datum.time_bucket.key"},
                {"type": "formula", "as": "time_end",
                 "expr": "datum.time_bucket.key + 1800000"},
                {"type": "formula", "as": "group", "expr": "datum.key"},
                {"type": "formula", "as": "count",
                 "expr": "datum.time_bucket.doc_count"},
                {"type": "stack", "groupby": ["time"], "field": "count",
                 "sort": {"field": "group"}, "as": ["y0", "y1"]},
            ],
        }, {
            "name": "legend",
            "source": "table",
            "transform": [
                {"type": "aggregate", "groupby": ["group"]},
                {"type": "collect", "sort": {"field": "group"}},
            ],
        }, {
            "name": "stats",
            "source": "table",
            "transform": [{"type": "aggregate",
                           "fields": ["time", "time_end", "y1"],
                           "ops": ["min", "max", "max"],
                           "as": ["time_min", "time_max", "count_max"]}],
        }],
        "scales": [
            {"name": "x", "type": "time",
             "domain": {"signal": "timeDomain"},
             "range": [0, {"signal": "width - 130"}]},
            {"name": "y", "type": "linear", "domain": {"signal": "yDomain"},
             "range": "height", "nice": True, "zero": True},
            {"name": "color", "type": "ordinal",
             "domain": {"data": "table", "field": "group"}, "range": "category"},
            {"name": "legendY", "type": "band",
             "domain": {"data": "legend", "field": "group"},
             "range": [{"signal": "18"}, {"signal": "height"}]},
        ],
        "axes": [
            {"orient": "bottom", "scale": "x", "title": TIME_FIELD,
             "format": "%H:%M"},
            {"orient": "left", "scale": "y", "title": "Alerts"},
        ],
        "signals": [{"name": "hovered", "value": None, "on": [
            {"events": "rect:mouseover", "update": "datum.group"},
            {"events": "rect:mouseout", "update": "null"},
            {"events": "@legendSymbol:mouseover", "update": "datum.group"},
            {"events": "@legendLabel:mouseover", "update": "datum.group"},
            {"events": "@legendSymbol:mouseout", "update": "null"},
            {"events": "@legendLabel:mouseout", "update": "null"},
        ]},
            {"name": "timeDomain",
             "update": "length(data('table'))"
                       " ? [data('stats')[0].time_min, data('stats')[0].time_max]"
                       " : [now() - 86400000, now()]"},
            {"name": "yDomain",
             "update": "[0, length(data('table')) ? data('stats')[0].count_max : 1]"},
        ],
        "marks": [{
            "type": "rect", "from": {"data": "table"}, "encode": {
                "enter": {"x": {"scale": "x", "field": "time"},
                          "x2": {"scale": "x", "field": "time_end"},
                          "y": {"scale": "y", "field": "y0"},
                          "y2": {"scale": "y", "field": "y1"},
                          "fill": {"scale": "color", "field": "group"}},
                "update": {
                    "opacity": [
                        {"test": "datum.group === hovered", "value": 1},
                        {"value": 0.45}],
                    "tooltip": {"signal":
                                "{'Time': timeFormat(datum.time, '%Y-%m-%d %H:%M'), "
                                "'Group': datum.group, 'Alerts': datum.count}"},
                },
            },
        }, {
            "name": "legendSymbol", "type": "symbol", "from": {"data": "legend"},
            "encode": {"enter": {
                "x": {"signal": "width - 120"},
                "y": {"scale": "legendY", "field": "group"},
                "shape": {"value": "circle"}, "size": {"value": 90},
                "fill": {"scale": "color", "field": "group"}},
                "update": {"opacity": [
                    {"test": "datum.group === hovered", "value": 1},
                    {"value": 0.55}]}},
        }, {
            "name": "legendLabel", "type": "text", "from": {"data": "legend"},
            "encode": {"enter": {
                "x": {"signal": "width - 102"},
                "y": {"scale": "legendY", "field": "group"},
                "dy": {"value": 4}, "text": {"field": "group"},
                "fill": {"value": "#DDDDDD"}, "fontSize": {"value": 10}},
                "update": {"opacity": [
                    {"test": "datum.group === hovered", "value": 1},
                    {"value": 0.55}]}},
        }, {
            "name": "legendTitle", "type": "text",
            "encode": {"enter": {
                "x": {"signal": "width - 120"}, "y": {"value": 2},
                "text": {"value": legend_title or ""},
                "fill": {"value": "#FFFFFF"}, "fontSize": {"value": 11},
                "fontWeight": {"value": "bold"}}},
        }],
    }
    vega_vis(osd, vid, title, spec)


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


def monitor(name, must, threshold, minutes, destination="", mode="gt",
            throttle_minutes=0, message=""):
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
                {"range": {TIME_FIELD: {"gte": f"now-{minutes}m"}}},
            ]}},
            "aggregations": {"count": {"value_count": {"field": "_id"}}}}}}],
        "triggers": [{"name": "threshold", "severity": "1",
                      "condition": {"script": {"source": painless, "lang": "painless"}},
                      "actions": ([{"name": "ntfy", "destination_id": destination,
                                    "throttle_enabled": throttle_minutes > 0,
                                    "throttle": {"unit": "MINUTES",
                                                 "value": throttle_minutes},
                                    "subject_template": {"source": name, "lang": "mustache"},
                                    "message_template": {"source": message or name,
                                                         "lang": "mustache"}}]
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


def action_throttle(action):
    """Normalise an action's notification throttle for comparison."""
    throttle = action.get("throttle") or {}
    return (bool(action.get("throttle_enabled")),
            throttle.get("unit") or "MINUTES",
            int(throttle.get("value") or 0))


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
        "throttles": sorted(action_throttle(action)
                            for trigger in triggers
                            for action in (trigger.get("actions") or [])),
        "templates": sorted(
            ((action.get("subject_template") or {}).get("source", ""),
             (action.get("message_template") or {}).get("source", ""))
            for trigger in triggers
            for action in (trigger.get("actions") or [])),
    }


DESTINATION_NAME = os.environ.get("NTFY_DEST", "ntfy-alerts")


def destination_body(ntfy_url):
    headers = {"Title": "IDS alert", "Priority": "4",
               "Tags": DESTINATION_NAME.replace("ntfy-", "")}
    password = os.environ.get("NTFY_ALERT_PASSWORD", "").strip('"').strip("'")
    if password:
        token = base64.b64encode(f"admin:{password}".encode()).decode()
        headers["Authorization"] = "Basic " + token
    return {"config": {"name": DESTINATION_NAME, "config_type": "webhook",
                       "webhook": {"url": ntfy_url, "method": "POST",
                                   "header_params": headers}}}


def put_destination(os, ntfy_url):
    """Create or converge the ntfy webhook, keeping its id when only the URL moved."""
    global CHANGED
    try:
        configs = call("GET", f"{os}/_plugins/_notifications/configs")
    except Exception:  # noqa: BLE001 - the notifications plugin is optional
        configs = {"config_list": []}
    body = destination_body(ntfy_url)
    for entry in configs.get("config_list", []):
        stored = entry.get("config") or {}
        if stored.get("name") == DESTINATION_NAME:
            if same(body["config"], stored):
                print(f"unchanged destination {DESTINATION_NAME}")
                return entry.get("config_id", "")
            call("PUT", f"{os}/_plugins/_notifications/configs/{entry.get('config_id', '')}",
                 body)
            CHANGED += 1
            print(f"changed destination {DESTINATION_NAME}")
            return entry.get("config_id", "")
    hits = search_quiet(f"{os}/_plugins/_alerting/destinations/_search",
                        {"query": {"match_all": {}}, "size": 100}
                        ).get("hits", {}).get("hits", [])
    for hit in hits:
        if hit.get("_source", {}).get("name") == DESTINATION_NAME:
            print(f"unchanged destination {DESTINATION_NAME}")
            return hit["_id"]
    try:
        created = call("POST", f"{os}/_plugins/_notifications/configs", body)
        CHANGED += 1
        print(f"changed destination {DESTINATION_NAME}")
        return created.get("config_id", "")
    except Exception:  # noqa: BLE001 - fall back to the legacy destinations API
        pass
    try:
        created = call("POST", f"{os}/_plugins/_alerting/destinations", {
            "name": DESTINATION_NAME, "type": "custom_webhook",
            "custom_webhook": {"url": ntfy_url, "method": "POST",
                               "header_params": {"Title": "IDS alert",
                                                 "Tags": "rotating_light"}},
        })
        CHANGED += 1
        print(f"changed destination {DESTINATION_NAME}")
        return created.get("_id", "")
    except Exception:  # noqa: BLE001 - OpenSearch 3 moved destinations to Notifications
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


def delete_monitor(os, name):
    """Remove a monitor the profile no longer owns."""
    global CHANGED
    hits = search_quiet(f"{os}/_plugins/_alerting/monitors/_search",
                        {"query": {"match_all": {}}, "size": 200}
                        ).get("hits", {}).get("hits", [])
    for hit in hits:
        if hit.get("_source", {}).get("name") == name:
            call("DELETE", f"{os}/_plugins/_alerting/monitors/{hit['_id']}")
            CHANGED += 1
            print(f"deleted monitor {name}")
            return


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


def vega_vis(osd, vid, title, spec):
    body = {
        "attributes": {
            "title": title,
            "visState": json.dumps({"title": title, "type": "vega", "aggs": [],
                                    "params": {"spec": json.dumps(spec)}}),
            "uiStateJSON": "{}",
            "description": "",
            "version": 1,
            "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps({
                "query": {"query": "", "language": "kuery"}, "filter": [],
                "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index"})},
        },
        "references": [{"name": "kibanaSavedObjectMeta.searchSourceJSON.index",
                        "type": "index-pattern", "id": INDEX_PATTERN_ID}],
    }
    put_object(osd, "visualization", vid, body)


def world_countries():
    """The bundled Natural Earth countries, keyed by their ISO 3166-1 alpha-2 code."""
    with open(WORLD_COUNTRIES_FILE, encoding="utf-8") as handle:
        return json.load(handle)["features"]


def vega_map(osd, vid, title, geo_field, country_field,
             latitude=20, longitude=0, zoom=2):
    """Country choropleth with pulsing per-grid-point markers, in the Vega map engine.

    The basemap and the country shapes are the bundled Natural Earth outlines,
    not the OpenSearch maps tile service: that service is not reachable from
    every host, and when its lookup fails Dashboards hands Leaflet an undefined
    tile URL for the default basemap, so the whole panel errors instead of
    drawing. Countries shade by the alert count in that country, a hovered
    country highlights, and each grid point is a small red dot with a staggered
    pulse ring; the count lives in the hover tooltip only. That reproduces the
    CrowdSec web UI's world map behaviour with Vega's own geo transforms.
    """
    spec = {
        "$schema": "https://vega.github.io/schema/vega/v5.json",
        "config": {"kibana": {
            "type": "map", "latitude": latitude, "longitude": longitude,
            "zoom": zoom, "zoomControl": True, "scrollWheelZoom": False,
            "mapStyle": False,
        }},
        "data": [{
            "name": "counts",
            "url": {
                "index": INDEX_PATTERN,
                "%context%": True,
                "%timefield%": TIME_FIELD,
                "body": {
                    "size": 0,
                    "aggs": {"byCountry": {"terms": {
                        "field": country_field, "size": 250}}},
                },
            },
            "format": {"property": "aggregations.byCountry.buckets"},
        }, {
            "name": "world",
            "values": world_countries(),
            "transform": [
                {"type": "lookup", "from": "counts", "key": "key",
                 "fields": ["iso2"], "values": ["doc_count"], "default": 0},
                {"type": "geoshape", "projection": "projection"},
            ],
        }, {
            "name": "highlight",
            "source": "world",
            "transform": [{"type": "filter",
                           "expr": "datum.iso2 === hoveredCountry"}],
        }, {
            "name": "table",
            "url": {
                "index": INDEX_PATTERN,
                "%context%": True,
                "%timefield%": TIME_FIELD,
                "body": {
                    "size": 0,
                    "aggs": {"gridSplit": {
                        "geotile_grid": {"field": geo_field, "precision": 4,
                                         "size": 10000},
                        "aggs": {"gridCentroid": {"geo_centroid": {"field": geo_field}}},
                    }},
                },
            },
            "format": {"property": "aggregations.gridSplit.buckets"},
            "transform": [
                {"type": "geopoint", "projection": "projection",
                 "fields": ["gridCentroid.location.lon",
                            "gridCentroid.location.lat"]},
                {"type": "formula", "as": "phase",
                 "expr": "abs((datum.gridCentroid.location.lon * 7"
                         " + datum.gridCentroid.location.lat * 13) % 360) / 360"},
            ],
        }, {
            "name": "countryStats",
            "source": "counts",
            "transform": [{"type": "aggregate", "fields": ["doc_count"],
                           "ops": ["max"], "as": ["max_count"]}],
        }],
        "scales": [
            {"name": "alertShade", "type": "linear",
             "domain": [0, {"signal": "countryMax"}],
             "range": ["#FCA5A5", "#DC2626", "#991B1B", "#7F1D1D"]},
        ],
        "signals": [
            {"name": "hoveredCountry", "value": None, "on": [
                {"events": "@country:mouseover", "update": "datum.iso2"},
                {"events": "@country:mouseout", "update": "null"},
            ]},
            {"name": "pulse", "value": 0, "on": [
                {"events": "timer{60}", "update": "(pulse + 0.03) % 1"},
            ]},
            {"name": "countryMax",
             "update": "length(data('counts')) ? data('countryStats')[0].max_count : 1"},
        ],
        "marks": [
            {"name": "country", "type": "shape", "from": {"data": "world"},
             "clip": True, "interactive": True,
             "encode": {"update": {
                 "shape": {"field": "shape"},
                 "fill": [
                     {"test": "datum.doc_count > 0",
                      "scale": "alertShade", "field": "doc_count"},
                     {"value": "#E3E7EC"}],
                 "stroke": {"value": "#9AA4B0"},
                 "strokeWidth": {"value": 0.4},
                 "tooltip": {"signal":
                             "{'Country': datum.name, 'Alerts': datum.doc_count}"},
             }}},
            {"name": "countryHighlight", "type": "shape",
             "from": {"data": "highlight"},
             "clip": True, "interactive": False,
             "encode": {"update": {
                 "shape": {"field": "shape"},
                 "fill": {"value": "#FFFFFF"},
                 "fillOpacity": {"value": 0.4},
             }}},
            {"name": "pulseRingDark", "type": "symbol",
             "from": {"data": "table"}, "interactive": False,
             "encode": {"update": {
                 "size": {"signal": "28 + 150 * ((pulse + datum.phase) % 1)"},
                 "fill": {"value": "transparent"},
                 "stroke": {"value": "#7F1D1D"},
                 "strokeWidth": {"value": 2.5},
                 "strokeOpacity": {"signal":
                                   "0.65 * (1 - ((pulse + datum.phase) % 1))"},
                 "xc": {"signal": "datum.x"}, "yc": {"signal": "datum.y"},
             }}},
            {"name": "pulseRingLight", "type": "symbol",
             "from": {"data": "table"}, "interactive": False,
             "encode": {"update": {
                 "size": {"signal": "28 + 150 * ((pulse + datum.phase) % 1)"},
                 "fill": {"value": "transparent"},
                 "stroke": {"value": "#FFFFFF"},
                 "strokeWidth": {"value": 1},
                 "strokeOpacity": {"signal":
                                   "0.65 * (1 - ((pulse + datum.phase) % 1))"},
                 "xc": {"signal": "datum.x"}, "yc": {"signal": "datum.y"},
             }}},
            {"name": "gridMarker", "type": "symbol", "from": {"data": "table"},
             "interactive": True,
             "encode": {"update": {
                 "size": {"value": 20},
                 "fill": {"value": "#DC2626"},
                 "stroke": {"value": "#FFFFFF"},
                 "strokeWidth": {"value": 0.75},
                 "xc": {"signal": "datum.x"}, "yc": {"signal": "datum.y"},
                 "tooltip": {"signal":
                             "{'Events': datum.doc_count, "
                             "'Longitude': datum.gridCentroid.location.lon, "
                             "'Latitude': datum.gridCentroid.location.lat}"},
             }}},
        ],
    }
    vega_vis(osd, vid, title, spec)
