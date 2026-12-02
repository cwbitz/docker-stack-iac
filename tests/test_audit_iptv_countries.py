"""Coverage for ``scripts/audit_iptv_countries.py``; no test touches the network."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = (pathlib.Path(__file__).resolve().parents[1]
          / "scripts" / "audit_iptv_countries.py")


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("audit_iptv_countries", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def test_iso3_normalizes_short_codes():
    assert MODULE.iso3("en") == "eng"
    assert MODULE.iso3("ENG") == "eng"
    assert MODULE.iso3("") == ""


def test_duplicates_group_the_same_display_name():
    entries = [{"name": "[US] AMC Latin America", "tvg_id": "AMCLatinAmerica.us@Panregional"},
               {"name": "[US] AMC Latin America", "tvg_id": "AMCLatinAmerica.us@SD"},
               {"name": "[US] Cinemax West", "tvg_id": "Cinemax.us@West"}]
    assert MODULE.duplicates(entries) == [
        {"name": "amc latin america",
         "tvg_ids": ["AMCLatinAmerica.us@Panregional", "AMCLatinAmerica.us@SD"]}]


def test_audit_country_classifies_dead_and_language(monkeypatch):
    entries = [
        {"tvg_id": "A.us@SD", "name": "[US] A", "languages": ["eng"]},
        {"tvg_id": "B.us@SD", "name": "[US] B", "languages": ["eng"]},
        {"tvg_id": "C.us@SD", "name": "[US] C", "languages": ["eng"]},
    ]
    monkeypatch.setattr(MODULE.audit, "stream_targets",
                        lambda entries, all_streams=False: [
                            ("A.us@SD", "https://a/ok.m3u8"),
                            ("B.us@SD", "https://b/dead.m3u8"),
                            ("C.us@SD", "https://c/ok.m3u8")])
    monkeypatch.setattr(MODULE.audit, "probe_urls_info",
                        lambda *args, **kwargs: {
                            "https://a/ok.m3u8": {"reason": "", "audio": ["eng"]},
                            "https://b/dead.m3u8": {"reason": "segment: HTTP 404",
                                                    "audio": []},
                            "https://c/ok.m3u8": {"reason": "", "audio": ["spa"]}})
    report = MODULE.audit_country("US", entries, {}, type("A", (), {
        "workers": 1, "timeout": 1, "max_seconds": 5, "insecure": False,
        "max_bytes": 1024})(), "now")
    assert report["dead_channels"] == ["B.us@SD"]
    assert report["dead_streams"] == [
        {"tvg_id": "B.us@SD", "url": "https://b/dead.m3u8",
         "error": "segment: HTTP 404"}]
    assert report["language_mismatches"] == [
        {"tvg_id": "C.us@SD", "name": "C", "expected": "eng",
         "audio": ["spa"], "url": "https://c/ok.m3u8"}]
