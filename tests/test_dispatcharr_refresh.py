"""Coverage for the pure helpers in ``scripts/dispatcharr_refresh.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "dispatcharr_refresh.py"


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: {}
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("dispatcharr_refresh", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def test_render_m3u_writes_the_extinf_attributes():
    text = MODULE.render_m3u([
        {"tvg_id": "Example.us@SD", "chno": 7, "logo": "https://img.example/x.png",
         "group": "Kids", "name": "Example (US)", "url": "https://cdn.example/live.m3u8"},
    ])
    assert text.splitlines()[0] == "#EXTM3U"
    assert 'tvg-id="Example.us@SD"' in text
    assert 'tvg-chno="7"' in text
    assert 'group-title="Kids"' in text
    assert text.splitlines()[2] == "https://cdn.example/live.m3u8"


def test_render_m3u_marks_a_resync_playlist():
    text = MODULE.render_m3u([{"tvg_id": "A.us@SD", "name": "A", "url": "u"}], "resync")
    assert text.splitlines()[1] == "# resync"


class FakeApi:
    def __init__(self, profiles):
        self.profiles = profiles
        self.calls = []

    def _request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if method == "GET" and path == "/api/channels/profiles/":
            return {"results": list(self.profiles)}
        if method == "POST" and path == "/api/channels/profiles/":
            return {"id": 100 + len(self.calls), "name": body["name"]}
        return {}


def test_ensure_profiles_creates_missing_and_drops_undeclared_lineups():
    api = FakeApi([{"id": 1, "name": "iptv-org"}, {"id": 2, "name": "iptv-org.Old"}])
    ids = MODULE.ensure_profiles(api, "iptv-org", ["US", "UK"])
    assert set(ids) == {"iptv-org", "iptv-org.US", "iptv-org.UK"}
    assert ("DELETE", "/api/channels/profiles/2/", None) in api.calls
    assert ("POST", "/api/channels/profiles/", {"name": "iptv-org.US", "start_empty": True}) in api.calls


def test_ensure_profiles_keeps_the_base_and_existing_lineups():
    api = FakeApi([{"id": 1, "name": "iptv-org"}, {"id": 2, "name": "iptv-org.US"}])
    ids = MODULE.ensure_profiles(api, "iptv-org", ["US"])
    assert ids == {"iptv-org": 1, "iptv-org.US": 2}
    assert api.calls == [("GET", "/api/channels/profiles/", None)]
