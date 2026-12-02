"""Coverage for ``scripts/audit_iptv_hosts.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types
import urllib.error

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "audit_iptv_hosts.py"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("audit_iptv_hosts", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()
NOW = "2026-11-20T00:00:00+00:00"


def test_lookup_reads_the_public_dns_state(monkeypatch):
    answers = {"A": (0, 1), "AAAA": (0, 0)}

    def fake(host, rtype, timeout=None, doh_url=None):
        return answers[rtype]

    monkeypatch.setattr(MODULE, "doh_answers", fake)
    assert MODULE.lookup("a.example") == "ok"
    answers["A"] = (3, 0)
    assert MODULE.lookup("a.example") == "missing"
    answers["A"] = (2, 0)
    assert MODULE.lookup("a.example") == "unknown"


def test_a_name_without_an_a_record_needs_an_a_record_on_aaaa(monkeypatch):
    def fake(host, rtype, timeout=None, doh_url=None):
        return {"A": (0, 0), "AAAA": (0, 1)}[rtype]

    monkeypatch.setattr(MODULE, "doh_answers", fake)
    assert MODULE.lookup("v6.example") == "ok"


def test_a_query_failure_is_unknown_not_missing(monkeypatch):
    def fake(host, rtype, timeout=None, doh_url=None):
        raise urllib.error.URLError("resolver unreachable")

    monkeypatch.setattr(MODULE, "doh_answers", fake)
    assert MODULE.lookup("a.example") == "unknown"


def test_misses_accumulate_on_no_address_and_reset_on_ok():
    state = {}
    MODULE.update(state, "a.example", "missing", NOW)
    MODULE.update(state, "a.example", "missing", NOW)
    assert state["a.example"]["misses"] == 2
    MODULE.update(state, "a.example", "ok", NOW)
    assert state["a.example"]["misses"] == 0
    assert state["a.example"]["last_ok"] == NOW


def test_a_temporary_failure_neither_counts_nor_clears():
    state = {"a.example": {"misses": 2, "last_status": "missing"}}
    MODULE.update(state, "a.example", "unknown", NOW)
    assert state["a.example"]["misses"] == 2
    assert state["a.example"]["last_status"] == "unknown"


def test_dead_hosts_needs_the_declared_number_of_confirmed_runs():
    state = {"a.example": {"misses": 3}, "b.example": {"misses": 2}, "c.example": {}}
    assert MODULE.dead_hosts(state, 3) == ["a.example"]


def test_write_dead_hosts_is_a_plain_consumer_list():
    state = {"a.example": {"misses": 3, "last_check": NOW}}
    path = pathlib.Path("/tmp/opencode/dead-hosts-test.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    MODULE.write_dead_hosts(str(path), ["a.example"], state)
    lines = path.read_text().splitlines()
    assert all(line.startswith("#") for line in lines[:2])
    assert lines[2].startswith("a.example  # misses=3")


def test_hosts_of_reads_both_metadata_shapes():
    entries = [
        {"streams": [{"url": "https://one.example/live.m3u8"},
                     {"url": "http://Two.Example:8000/x"}]},
        {"url": "https://three.example/live.m3u8"},
        {"name": "no stream"},
    ]
    assert MODULE.hosts_of(entries) == ["one.example", "three.example", "two.example"]


def test_a_broken_resolver_run_is_refused(monkeypatch):
    monkeypatch.setattr(MODULE, "lookup", lambda host, timeout=None, doh_url=None: "missing")
    state = {"a.example": {"misses": 1}}
    with __import__("pytest").raises(SystemExit):
        MODULE.audit(["a.example", "b.example", "c.example"], state)
    assert state == {"a.example": {"misses": 1}}


def test_an_ip_literal_needs_no_dns(monkeypatch):
    called = []

    def fake(*args, **kwargs):
        called.append(args)
        return (3, 0)

    monkeypatch.setattr(MODULE, "doh_answers", fake)
    assert MODULE.lookup("192.0.2.10") == "ok"
    assert called == []


def test_audit_deadline_marks_unreached_hosts_unknown_without_hanging(monkeypatch):
    import time

    def slow(host, timeout=None, doh_url=None):
        if host == "stuck.example":
            time.sleep(2)
            return "ok"
        return "ok"

    monkeypatch.setattr(MODULE, "lookup", slow)
    state = {"stuck.example": {"misses": 2, "last_status": "missing"}}
    started = time.monotonic()
    MODULE.audit(["stuck.example", "fast.example"], state, workers=2,
                 max_seconds=0.3)
    assert time.monotonic() - started < 1.5
    assert state["fast.example"]["last_status"] == "ok"
    assert state["stuck.example"]["last_status"] == "unknown"
    assert state["stuck.example"]["misses"] == 2
