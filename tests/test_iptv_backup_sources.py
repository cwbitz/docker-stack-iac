"""Coverage for the backup-source adapters; no network."""
from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
SCRIPT = ROOT / "scripts" / "iptv_backup_sources.py"


def _load():
    spec = importlib.util.spec_from_file_location("iptv_backup_sources", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def test_source_urls_accepts_a_string_or_a_list():
    assert MODULE.source_urls("https://example.com/a.json") == [
        "https://example.com/a.json"]
    assert MODULE.source_urls([
        "https://example.com/a.json", "", "https://example.com/b.m3u"]) == [
        "https://example.com/a.json", "https://example.com/b.m3u"]


def test_m3u_maps_by_exact_tvg_id_and_normalized_name(tmp_path):
    source = tmp_path / "backup.m3u"
    source.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-id="CCTV1.cn@HD",CCTV-1 (1080p)\n'
        "http://example.com/cctv1.m3u8\n"
        "#EXTINF:-1 tvg-name=\"CCTV2\",CCTV2\n"
        "http://example.com/cctv2.m3u8\n"
        "#EXTINF:-1 tvg-name=\"CCTV-5+\",CCTV-5+ (1080p)\n"
        "http://example.com/cctv5plus.m3u8\n",
        encoding="utf-8")
    known = {"CCTV1.cn@HD", "CCTV2.cn@SD", "CCTV5Plus.cn@SD"}
    index = {
        "cctv1": ["CCTV1.cn@HD", "CCTV1.cn@SD"],
        "cctv2": ["CCTV2.cn@SD"],
        "cctv5+": ["CCTV5Plus.cn@SD"],
    }
    groups = MODULE.m3u_groups(source.read_text(encoding="utf-8"), known, index)
    assert [row["url"] for row in groups["CCTV1.cn@HD"]] == [
        "http://example.com/cctv1.m3u8"]
    assert [row["url"] for row in groups["CCTV2.cn@SD"]] == [
        "http://example.com/cctv2.m3u8"]
    assert [row["url"] for row in groups["CCTV5Plus.cn@SD"]] == [
        "http://example.com/cctv5plus.m3u8"]
    assert "CCTV1.cn@SD" not in groups


def test_m3u_name_mapping_supports_channels_without_tvg_id(tmp_path):
    source = tmp_path / "backup.m3u"
    source.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 group-title="XXX",Miami TV\n'
        "http://example.com/miami.m3u8\n",
        encoding="utf-8")
    groups = MODULE.m3u_groups(source.read_text(encoding="utf-8"),
                              {"id:16816"}, {"miamitv": ["id:16816"]})
    assert list(groups) == ["id:16816"]


def test_m3u_reads_referer_and_user_agent(tmp_path):
    source = tmp_path / "backup.m3u"
    source.write_text(
        "#EXTM3U\n"
        '#EXTINF:-1 tvg-id="CCTV1.cn@HD",CCTV-1\n'
        "#EXTVLCOPT:http-referrer=https://example.com/\n"
        "#EXTVLCOPT:http-user-agent=Agent/1\n"
        "http://example.com/cctv1.m3u8\n",
        encoding="utf-8")
    groups = MODULE.m3u_groups(source.read_text(encoding="utf-8"),
                              {"CCTV1.cn@HD"}, {})
    assert groups["CCTV1.cn@HD"][0]["referrer"] == "https://example.com/"
    assert groups["CCTV1.cn@HD"][0]["user_agent"] == "Agent/1"


def test_json_source_keeps_only_known_tvg_ids(tmp_path):
    source = tmp_path / "streams.json"
    source.write_text(
        '[{"channel": "CCTV1.cn", "feed": "HD",'
        ' "url": "http://example.com/a.m3u8"},'
        ' {"channel": "Other.cn", "feed": "SD",'
        ' "url": "http://example.com/b.m3u8"}]',
        encoding="utf-8")
    groups = MODULE.json_groups(source.read_text(encoding="utf-8"),
                                {"CCTV1.cn@HD"})
    assert list(groups) == ["CCTV1.cn@HD"]
    assert [row["url"] for row in groups["CCTV1.cn@HD"]] == [
        "http://example.com/a.m3u8"]


def test_name_normalization_matches_cctv_aliases():
    assert MODULE.normalize_name("[CN] CCTV-10") == "cctv10"
    assert MODULE.normalize_name("CCTV10") == "cctv10"
    assert MODULE.normalize_name("[CN] CCTV-5+") == "cctv5+"
    assert MODULE.normalize_name("CCTV5+") == "cctv5+"
    assert MODULE.normalize_name("Miami Tv México") == "miamitvmexico"
