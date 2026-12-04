"""Coverage for the Snort3 OpenSearch Dashboards provisioner."""
from __future__ import annotations

import json
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
OPENSEARCH = ROOT / "roles/observability/files/opensearch"
sys.path.insert(0, str(OPENSEARCH))

import provision_ids_dashboard as p  # noqa: E402
import provision_snort3 as snort3  # noqa: E402


def test_snort3_provisioner_builds_a_separate_profile(monkeypatch, capsys):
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
    monkeypatch.setattr(sys, "argv", ["provision_snort3.py",
                                      "--os", "http://os", "--osd", "http://osd"])

    assert snort3.main() is None

    text = json.dumps(calls)
    assert "ids-snort3" in text
    assert "snort3-*" in text
    assert "snort3-alerts" in text
    assert "snort3-overview" in text
    assert "Snort3: alert rate spike" in text
    assert "Snort3: anomaly detected" in text
    assert "snort3-alert-volume" in text
    assert "suricata-*" not in text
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
                if body.get("attributes", {}).get("title") == "Snort3 IDS (OpenSearch)")


def test_dashboard_refresh_interval_follows_the_argument(monkeypatch):
    bodies = fake_calls(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["provision_snort3.py", "--os", "http://os",
                                      "--osd", "http://osd",
                                      "--refresh-interval-seconds", "600"])

    snort3.main()

    assert dashboard_body(bodies)["attributes"]["refreshInterval"] == {
        "pause": False, "value": 600000}


def test_dashboard_refresh_interval_defaults_to_five_minutes(monkeypatch):
    monkeypatch.delenv("OSD_REFRESH_INTERVAL_SECONDS", raising=False)
    bodies = fake_calls(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["provision_snort3.py", "--os", "http://os",
                                      "--osd", "http://osd"])

    snort3.main()

    assert dashboard_body(bodies)["attributes"]["refreshInterval"] == {
        "pause": False, "value": 300000}


def test_refresh_interval_below_five_seconds_is_rejected(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["provision_snort3.py",
                                      "--refresh-interval-seconds", "0"])

    with pytest.raises(SystemExit):
        snort3.main()


def test_stacked_timeline_legend_hover_is_a_real_mark(monkeypatch):
    specs = []
    monkeypatch.setattr(p, "vega_vis",
                        lambda osd, vid, title, spec: specs.append(spec))
    p.FIELDS = {"priority"}
    p.vega_stacked_timeline(None, "vis", "Alert priority", "priority",
                            5, legend_title="Priority")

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
                {"_id": "mon1", "_source": {"name": "Snort3: engine silent (no events)"}},
            ]}}
        return {}

    monkeypatch.setattr(p, "call", fake)
    p.delete_monitor("http://os", "Snort3: engine silent (no events)")
    assert ("DELETE", "http://os/_plugins/_alerting/monitors/mon1", None) in calls
