"""Coverage for the channel-profile selection in ``build_profile_channels.py``."""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_profile_channels.py"


def _load():
    spec = importlib.util.spec_from_file_location("build_profile_channels", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def _sets(monkeypatch, mapping):
    monkeypatch.setattr(MODULE, "tvg_ids", lambda url: mapping.get(url, set()))


def test_each_dimension_is_unioned_then_intersected(monkeypatch):
    mapping = {
        "https://x/categories/animation.m3u": {"a", "b", "c"},
        "https://x/categories/family.m3u": {"b", "c", "d"},
        "https://x/countries/us.m3u": {"b", "c", "e"},
        "https://x/countries/ca.m3u": {"c", "d"},
    }
    _sets(monkeypatch, mapping)
    selected = MODULE.selection(
        "p", {"categories": ["animation", "family"], "countries": ["US", "CA"]}, "https://x")
    assert selected == {"b", "c", "d"}


def test_exclude_categories_subtracts(monkeypatch):
    mapping = {
        "https://x/categories/kids.m3u": {"a", "b", "c"},
        "https://x/categories/xxx.m3u": {"b"},
    }
    _sets(monkeypatch, mapping)
    selected = MODULE.selection(
        "p", {"categories": ["kids"], "exclude_categories": ["xxx"]}, "https://x")
    assert selected == {"a", "c"}


def test_slugs_are_lowercased_for_the_url(monkeypatch):
    calls = []

    def fake(url):
        calls.append(url)
        return {"https://x/countries/us.m3u": {"a"},
                "https://x/categories/animation.m3u": {"a"}}.get(url, set())

    monkeypatch.setattr(MODULE, "tvg_ids", fake)
    MODULE.selection("p", {"categories": ["Animation"], "countries": ["US"]}, "https://x")
    assert calls == ["https://x/categories/animation.m3u",
                     "https://x/countries/us.m3u"]


def test_empty_intersection_fails(monkeypatch):
    _sets(monkeypatch, {"https://x/categories/animation.m3u": {"a"},
                        "https://x/countries/us.m3u": {"b"}})
    with pytest.raises(SystemExit):
        MODULE.selection("p", {"categories": ["animation"], "countries": ["us"]}, "https://x")


def test_no_dimension_fails():
    with pytest.raises(SystemExit):
        MODULE.selection("p", {}, "https://x")


def test_transient_url_error_is_retried(monkeypatch):
    attempts = []
    payload = b'tvg-id="a"\n'

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return payload

    def fake_urlopen(request, timeout):
        attempts.append(timeout)
        if len(attempts) == 1:
            raise __import__("urllib.error", fromlist=["URLError"]).URLError("handshake timed out")
        return Response()

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(MODULE.time, "sleep", lambda _: None)
    assert MODULE.tvg_ids("https://x/test.m3u") == {"a"}
    assert len(attempts) == 2


def test_persistent_url_error_fails_after_retries(monkeypatch):
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(timeout)
        raise __import__("urllib.error", fromlist=["URLError"]).URLError("still down")

    monkeypatch.setattr(MODULE.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(MODULE.time, "sleep", lambda _: None)
    with pytest.raises(SystemExit, match="still down"):
        MODULE.tvg_ids("https://x/test.m3u")
    assert len(calls) == 3
