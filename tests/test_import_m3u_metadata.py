"""Coverage for the M3U -> metadata converter and the provider dispatcher."""
from __future__ import annotations

import argparse
import importlib.util
import pathlib
import sys
import types

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "iptv_adapters" / "m3u" / "import_m3u_metadata.py"
GENERATOR = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "generate_iptv_metadata.py"


def load(name: str, path: pathlib.Path):
    stub = types.ModuleType("yaml")
    stub.safe_dump = lambda *args, **kwargs: ""
    stub.safe_load = lambda *args, **kwargs: {}
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


M3U = """#EXTM3U url-logos="https://logo.example/"
#EXTINF:-1 tvg-id="a" tvg-name="Alpha" tvg-logo="a.png" group-title="News",Alpha HD
http://example.com/a.m3u8
# #EXTINF:-1 tvg-id="skip",Skip
# http://example.com/skip
#EXTINF:-1 tvg-name="该频道节目单尚无",Beta
http://example.com/b.m3u8
#EXTINF:-1 tvg-name="该频道节目单尚无",Beta 4K
http://example.com/b4k.m3u8
#EXTINF:-1 tvg-id="c" group-title="央视",Gamma
#EXTVLCOPT:http-user-agent=TestAgent
rtsp://example.com/c
#EXTINF:-1 tvg-id="d",Delta
http://example.com/d.m3u8
"""


def args(**overrides):
    base = argparse.Namespace(
        m3u="in.m3u", out="out.yml", country_code="CN", country="China",
        language="Chinese", group="General", group_map=None, group_map_json=None,
        epg_site="epg.example", epg_lang="zh", epg_site_id_template="{tvg_id}",
        epg_map=None, epg_map_json=None, tvg_id_prefix="P.", name_source="auto",
        include_non_http=False,
    )
    for key, value in overrides.items():
        setattr(base, key, value)
    return base


def test_parser_keeps_quoted_commas_and_vlc_options():
    module = load("import_m3u_metadata_parse", SCRIPT)
    header, rows = module.parse_m3u(M3U, include_non_http=False)
    assert header["url-logos"] == "https://logo.example/"
    assert [row["attrs"].get("tvg-id") for row in rows] == ["a", None, None, "d"]
    assert rows[0]["display"] == "Alpha HD"
    header, rows = module.parse_m3u(M3U, include_non_http=True)
    assert rows[3]["url"].startswith("rtsp://")
    assert rows[3]["options"]["http-user-agent"] == "TestAgent"


def test_placeholder_tvg_name_falls_back_to_display_and_merges_variants():
    module = load("import_m3u_metadata_build", SCRIPT)
    header, rows = module.parse_m3u(M3U, include_non_http=False)
    entries, summary = module.build_entries(
        rows, args(), {"News": "Newsroom"}, {}, header.get("url-logos", ""))
    assert [entry["name"] for entry in entries] == ["Alpha", "Beta", "Delta"]
    assert [entry["tvg_id"] for entry in entries] == ["a", "P.Beta", "d"]
    assert entries[0]["group"] == "Newsroom"
    assert entries[1]["group"] == "General"
    assert entries[1]["streams"][0]["url"].endswith("b.m3u8")
    assert entries[1]["streams"][1]["url"].endswith("b4k.m3u8")
    assert entries[0]["logo"] == "https://logo.example/a.png"
    assert summary["merged"] == 1


def test_epg_default_and_per_channel_map():
    module = load("import_m3u_metadata_epg", SCRIPT)
    _, rows = module.parse_m3u(M3U, include_non_http=False)
    entries, _ = module.build_entries(
        rows, args(), {},
        {"d": {"site": "other.example", "site_id": "delta", "lang": "en"}}, "")
    assert entries[0]["epg"] == {"site": "epg.example", "site_id": "a", "lang": "zh"}
    assert entries[2]["epg"] == {"site": "other.example", "site_id": "delta", "lang": "en"}


def test_dispatcher_builds_converter_arguments():
    module = load("generate_iptv_metadata", GENERATOR)
    argv = module._converter_argv({
        "name": "provider-x",
        "m3u": "provider-x/source.m3u",
        "metadata": {
            "country_code": "CN",
            "country": "China",
            "language": "Chinese",
            "group": "General",
            "name_source": "display",
            "group_map": {"News": "Newsroom"},
            "epg": {"site": "epg.example", "lang": "zh", "site_id": "{name}"},
            "epg_map": {"a": {"site": "x", "site_id": "a", "lang": "en"}},
        },
    }, "/config/provider-x/source.m3u", "/out/metadata.yml")
    assert argv[argv.index("--name-source") + 1] == "display"
    assert argv[argv.index("--group-map-json") + 1] == '{"News": "Newsroom"}'
    assert argv[argv.index("--epg-site-id-template") + 1] == "{name}"
    assert "--epg-map-json" in argv


def test_dispatcher_uses_metadata_api_base_and_epg_sites(monkeypatch, tmp_path):
    module = load("generate_iptv_metadata", GENERATOR)
    stub = sys.modules["yaml"]
    monkeypatch.setattr(stub, "safe_load", lambda *args, **kwargs: {
        "providers": [{
            "name": "provider-x",
            "playlist": "provider-x/playlists/playlist-00.yml",
            "metadata": {
                "api_base": "https://mirror.example/api",
                "epg_sites": ["one.example", "two.example"],
            },
        }]
    })
    seen = {}

    def load_api(base):
        seen["base"] = base
        return {}

    def build(api, excluded, sites):
        seen["sites"] = sites
        return []

    monkeypatch.setattr(module.iptv_org_adapter.iptv, "load_api", load_api)
    monkeypatch.setattr(module.iptv_org_adapter.iptv, "build", build)
    sources = tmp_path / "sources.yml"
    sources.write_text("providers: []\n", encoding="utf-8")
    assert module.generate(str(sources), "provider-x",
                           str(tmp_path / "metadata.yml")) == 0
    assert seen["base"] == "https://mirror.example/api"
    assert seen["sites"] == {"one.example", "two.example"}
