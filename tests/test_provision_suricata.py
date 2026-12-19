"""Coverage for the Suricata OpenSearch Dashboards provisioner."""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPENSEARCH = ROOT / "roles/observability/files/opensearch"
sys.path.insert(0, str(OPENSEARCH))

import provision_ids_dashboard as p  # noqa: E402
import provision_suricata as suricata  # noqa: E402


def test_suricata_provisioner_builds_a_separate_profile(monkeypatch, capsys):
    calls = []

    def fake(method, url, body=None, timeout=30, raw=False):
        calls.append((method, url, body))
        if method == "GET":
            if "_index_template" in url or "/api/saved_objects/" in url:
                raise RuntimeError(f"{method} {url} -> 404: missing")
            if "_settings" in url:
                return {}
            if "_fields_for_wildcard" in url:
                return {"fields": []}
            if "_notifications/configs" in url:
                return {"config_list": []}
            if "_alerting/monitors/_search" in url:
                return {"hits": {"hits": []}}
            if "_anomaly_detection/detectors/_search" in url:
                return {"hits": {"hits": []}}
            return {}
        if "_notifications/configs" in url:
            return {"config_id": "dest1"}
        if "_alerting/monitors" in url:
            return {"_id": "mon1"}
        if "_anomaly_detection/detectors" in url:
            return {"_id": "det1"}
        return {}

    monkeypatch.setattr(p, "call", fake)
    monkeypatch.setattr(sys, "argv", ["provision_suricata.py",
                                      "--os", "http://os", "--osd", "http://osd"])

    assert suricata.main() is None

    text = json.dumps(calls)
    assert "/_index_template/ids" in text
    assert "suricata-*" in text
    assert "suricata-alerts" in text
    assert "suricata-overview" in text
    assert "Suricata: alert rate spike" in text
    assert "Suricata: anomaly detected" in text
    assert "suricata-alert-volume" in text
    assert "event_type:alert" in text
    assert "SUMMARY changed=" in capsys.readouterr().out


def fake_calls(monkeypatch):
    """Record every body the provisioner sends, and answer like a fresh cluster."""
    bodies = []

    def fake(method, url, body=None, timeout=30, raw=False):
        if body is not None:
            bodies.append(body)
        if method == "GET":
            if "_index_template" in url or "/api/saved_objects/" in url:
                raise RuntimeError(f"{method} {url} -> 404: missing")
            if "_settings" in url:
                return {}
            if "_fields_for_wildcard" in url:
                return {"fields": []}
            if "_notifications/configs" in url:
                return {"config_list": []}
            if "_alerting/monitors/_search" in url:
                return {"hits": {"hits": []}}
            if "_anomaly_detection/detectors/_search" in url:
                return {"hits": {"hits": []}}
        return {}

    monkeypatch.setattr(p, "call", fake)
    return bodies


def dashboard_body(bodies):
    return next(body for body in bodies
                if body.get("attributes", {}).get("title") == "Suricata IDS")


def test_dashboard_refresh_interval_follows_the_argument(monkeypatch):
    bodies = fake_calls(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["provision_suricata.py", "--os", "http://os",
                                      "--osd", "http://osd",
                                      "--refresh-interval-seconds", "600"])

    suricata.main()

    assert dashboard_body(bodies)["attributes"]["refreshInterval"] == {
        "pause": False, "value": 600000}


def test_dashboard_refresh_interval_defaults_to_five_minutes(monkeypatch):
    monkeypatch.delenv("OSD_REFRESH_INTERVAL_SECONDS", raising=False)
    bodies = fake_calls(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["provision_suricata.py", "--os", "http://os",
                                      "--osd", "http://osd"])

    suricata.main()

    assert dashboard_body(bodies)["attributes"]["refreshInterval"] == {
        "pause": False, "value": 300000}


def test_dashboard_opens_on_the_last_week(monkeypatch):
    bodies = fake_calls(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["provision_suricata.py", "--os", "http://os",
                                      "--osd", "http://osd"])

    suricata.main()

    attributes = dashboard_body(bodies)["attributes"]
    assert attributes["timeRestore"] is True
    assert attributes["timeFrom"] == "now-7d"
    assert attributes["timeTo"] == "now"


def test_dashboard_search_source_highlights_and_versions(monkeypatch):
    bodies = fake_calls(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["provision_suricata.py", "--os", "http://os",
                                      "--osd", "http://osd"])

    suricata.main()

    source = json.loads(
        dashboard_body(bodies)["attributes"]["kibanaSavedObjectMeta"]["searchSourceJSON"])
    assert source["highlightAll"] is True
    assert source["version"] is True
    assert "index" not in source


def test_refresh_interval_below_five_seconds_is_rejected(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["provision_suricata.py",
                                      "--refresh-interval-seconds", "0"])

    with pytest.raises(SystemExit):
        suricata.main()


def vega_specs(monkeypatch):
    specs = []
    monkeypatch.setattr(p, "vega_vis",
                        lambda osd, vid, title, spec: specs.append(spec))
    p.FIELDS = {"alert.signature"}
    p.vega_terms_bar(None, "bar", "Country counts", "alert.signature")
    p.vega_stacked_timeline(None, "timeline", "Alert severity", "alert.signature")
    p.vega_map(None, "map", "Sources", "src_geo_location", "src_geo_country")
    return specs


def signal_update(spec, name):
    return next(signal["update"] for signal in spec["signals"]
                if signal["name"] == name)


def test_vega_value_scales_stay_finite_without_data(monkeypatch):
    bar, timeline, geo = vega_specs(monkeypatch)
    empty_guard = "[0, length(data('table')) ?"

    for spec in (bar, timeline):
        stats = next(dataset for dataset in spec["data"] if dataset["name"] == "stats")
        assert stats["source"] == "table"
    assert geo["data"][0]["name"] == "counts"

    assert bar["scales"][1]["domain"] == {"signal": "yDomain"}
    assert signal_update(bar, "yDomain").startswith(empty_guard)

    assert timeline["scales"][0]["domain"] == {"signal": "timeDomain"}
    assert timeline["scales"][1]["domain"] == {"signal": "yDomain"}
    assert signal_update(timeline, "yDomain").startswith(empty_guard)
    assert signal_update(timeline, "timeDomain").startswith(
        "length(data('table')) ? [data('stats')[0].time_min")
    assert "now()" in signal_update(timeline, "timeDomain")


def test_vega_map_shades_countries_and_pulses_its_markers(monkeypatch):
    bar, timeline, geo = vega_specs(monkeypatch)
    assert geo["config"]["kibana"]["mapStyle"] is False

    world = next(dataset for dataset in geo["data"] if dataset["name"] == "world")
    assert world["values"]
    assert any(feature.get("iso2") for feature in world["values"])
    lookup = world["transform"][0]
    assert lookup["type"] == "lookup"
    assert lookup["from"] == "counts"
    assert lookup["fields"] == ["iso2"]
    assert world["transform"][1] == {"type": "geoshape", "projection": "projection"}

    counts = next(dataset for dataset in geo["data"] if dataset["name"] == "counts")
    assert counts["format"] == {"property": "aggregations.byCountry.buckets"}
    assert counts["url"]["body"]["aggs"]["byCountry"]["terms"]["missing"] == "UNKNOWN"

    shade = next(scale for scale in geo["scales"] if scale["name"] == "alertShade")
    assert shade["type"] == "quantize"
    assert shade["domain"] == [0, {"signal": "countryMax"}]
    assert shade["range"] == ["#FCA5A5", "#DC2626", "#991B1B", "#7F1D1D"]

    signals = {signal["name"]: signal for signal in geo["signals"]}
    assert signals["hoveredCountry"]["on"][0]["events"] == "@country:mouseover"
    assert signals["pulse"]["on"][0]["events"] == "timer{60}"

    table = next(dataset for dataset in geo["data"] if dataset["name"] == "table")
    assert any(transform["type"] == "formula" and transform["as"] == "phase"
               for transform in table["transform"])

    country = next(mark for mark in geo["marks"] if mark["name"] == "country")
    assert country["type"] == "shape"
    assert country["from"] == {"data": "world"}
    assert country["encode"]["update"]["shape"] == {"field": "shape"}
    assert any(entry.get("scale") == "alertShade"
               and entry.get("field") == "doc_count"
               for entry in country["encode"]["update"]["fill"])

    assert "opacity" not in country["encode"]["update"]
    assert country["encode"]["update"]["stroke"] == {"value": "#FFFFFF"}
    assert country["encode"]["update"]["strokeWidth"] == {"value": 0.5}
    names = [mark.get("name") for mark in geo["marks"]]
    assert names == ["country", "pulseRingDark", "pulseRingLight", "gridMarker"]

    fill = country["encode"]["update"]["fill"]
    assert fill[0] == {"test": "datum.iso2 === hoveredCountry && datum.doc_count > 0",
                       "scale": "hoverShade", "field": "doc_count"}
    assert fill[2] == {"test": "datum.iso2 === hoveredCountry", "value": "#C3C4C8"}
    hover = next(scale for scale in geo["scales"] if scale["name"] == "hoverShade")
    assert hover["range"] == ["#D68C8C", "#BB2020", "#821717", "#6C1919"]
    assert hover["type"] == "quantize"
    assert all(scale["name"] != "highlight" for scale in geo["scales"])
    marker = geo["marks"][-1]
    assert marker["encode"]["update"]["size"] == {"value": 20}
    assert marker["encode"]["update"]["fill"] == {"value": "#DC2626"}
    assert marker["encode"]["update"]["stroke"] == {"value": "#FFFFFF"}


def test_heatmap_time_range_matches_the_dashboard_default():
    histogram = p.date_histogram()
    assert histogram["params"]["timeRange"] == {"from": p.TIME_RANGE, "to": "now"}
    assert p.TIME_RANGE == "now-7d"


def test_world_countries_use_the_winding_d3_expects():
    features = p.world_countries()
    assert len(features) > 100

    def signed_area(ring):
        return sum(x1 * y2 - x2 * y1
                   for (x1, y1), (x2, y2) in zip(ring, ring[1:])) / 2

    for feature in features:
        assert feature["iso2"]
        for polygon in feature["geometry"]["coordinates"]:
            for index, ring in enumerate(polygon):
                area = signed_area(ring)
                assert (area < 0) if index == 0 else (area > 0), (
                    f"{feature['iso2']} ring {index} is wound the wrong way")


def test_stacked_timeline_legend_hover_is_a_real_mark(monkeypatch):
    specs = []
    monkeypatch.setattr(p, "vega_vis",
                        lambda osd, vid, title, spec: specs.append(spec))
    p.FIELDS = {"alert.severity"}
    p.vega_stacked_timeline(None, "vis", "Alert severity", "alert.severity",
                            5, legend_title="Severity")

    spec = specs[0]
    names = [mark.get("name") for mark in spec["marks"]]
    assert "legendSymbol" in names and "legendLabel" in names
    events = [event["events"] for event in spec["signals"][0]["on"]]
    assert "@legendSymbol:mouseover" in events
    assert "@legendLabel:mouseover" in events
    legend_y = next(scale for scale in spec["scales"]
                    if scale["name"] == "legendY")
    assert legend_y["range"] == [{"signal": "18"}, {"signal": "height"}]


def test_monitor_throttle_is_applied_and_comparable():
    body = p.monitor("silent", "*", 0, 60, "dest", mode="eq",
                     throttle_minutes=720)
    action = body["triggers"][0]["actions"][0]
    assert action["throttle_enabled"] is True
    assert action["throttle"] == {"unit": "MINUTES", "value": 720}

    stored = json.loads(json.dumps(body))
    stored["triggers"] = [{"threshold": stored["triggers"][0]}]
    assert p.same(p.monitor_signature(body), p.monitor_signature(stored))


def test_delete_monitor_removes_the_retired_silence_monitor(monkeypatch):
    calls = []

    def fake(method, url, body=None, timeout=30, raw=False):
        calls.append((method, url, body))
        if method == "GET" and "_alerting/monitors/_search" in url:
            return {"hits": {"hits": [
                {"_id": "mon1", "_source": {"name": "Suricata: engine silent (no events)"}},
            ]}}
        return {}

    monkeypatch.setattr(p, "call", fake)
    p.delete_monitor("http://os", "Suricata: engine silent (no events)")
    assert ("DELETE", "http://os/_plugins/_alerting/monitors/mon1", None) in calls
