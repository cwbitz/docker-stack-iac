"""The IPTV routing fragment generator and its country/fallback contract."""
from __future__ import annotations

import importlib.util
import pathlib

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "build_iptv_routing.py"


def load_module():
    spec = importlib.util.spec_from_file_location("build_iptv_routing", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()

METADATA = """\
- name: A
  country_code: US
  url: "https://a.example/stream.m3u8"
- name: B
  country_code: UK
  url: "http://192.0.2.10:8080/live.m3u8"
- name: C
  country_code: MO
  url: "https://c.example/stream.m3u8"
- name: D
  country_code: US
  url: "https://shared.example/one.m3u8"
- name: E
  country_code: CA
  url: "https://shared.example/two.m3u8"
"""

DEFAULTS = """\
dns {
    upstream {
        googledns_hk: 'https://198.51.100.53/dns-query' -> HK
        googledns_us: 'https://198.51.100.53/dns-query' -> US
        googledns_uk: 'https://198.51.100.53/dns-query' -> UK
        googledns_ca: 'https://198.51.100.53/dns-query' -> CA
        googledns_iptv: 'https://198.51.100.53/dns-query' -> IPTV
    }
}
"""


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_country_group_shared_group_and_unknown_country(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", METADATA)))
    groups = MODULE.load_groups(str(write(tmp_path, "defaults.dae", DEFAULTS)))
    chosen = MODULE.choose_groups(channels, groups, "HK")
    assert chosen["a.example"] == "US"
    assert chosen["c.example"] == "IPTV"
    assert chosen["shared.example"] == "IPTV"


def test_ip_literal_uses_dip_and_never_dns(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", METADATA)))
    groups = MODULE.load_groups(str(write(tmp_path, "defaults.dae", DEFAULTS)))
    output = MODULE.render(MODULE.choose_groups(channels, groups, "HK"), "HK")
    assert 'qname(full: "192.0.2.10")' not in output
    assert 'domain(' in output
    assert '        full: "192.0.2.10",' not in output
    assert "    dip(" in output
    assert "        192.0.2.10" in output
    assert ") -> UK" in output


def test_an_unknown_country_is_rendered_on_the_shared_group(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", METADATA)))
    groups = MODULE.load_groups(str(write(tmp_path, "defaults.dae", DEFAULTS)))
    output = MODULE.render(MODULE.choose_groups(channels, groups, "HK"), "HK")
    assert 'qname(full: "c.example") -> googledns_iptv' in output
    assert output.endswith("\n") and not output.endswith("\n\n")


CN_METADATA = """\
- name: CN
  country_code: CN
  url: "https://cn.example/a.m3u8"
- name: US
  country_code: US
  url: "https://us.example/a.m3u8"
- name: EX
  country_code: US
  url: "https://excluded.example/a.m3u8"
"""


def test_cn_is_direct_and_excluded_hosts_are_skipped(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", CN_METADATA)))
    groups = MODULE.load_groups(str(write(tmp_path, "defaults.dae", DEFAULTS)))
    excluded = MODULE.load_excluded(
        str(write(tmp_path, "exclude.txt", "excluded.example  # delegated\n*.cbs.example\n\n")))
    assert MODULE.is_excluded("excluded.example", excluded)
    assert MODULE.is_excluded("cdn.cbs.example", excluded)
    chosen = MODULE.choose_groups(channels, groups, "HK", excluded=excluded,
                                  skip_countries=MODULE.SKIP_COUNTRIES)
    assert chosen["cn.example"] == MODULE.DIRECT
    assert "excluded.example" not in chosen
    assert chosen["us.example"] == "US"
    output = MODULE.render(chosen, "HK")
    assert 'qname(full: "cn.example") -> alidns' in output
    assert 'full: "cn.example"' in output
    assert ") -> direct" in output
    assert "excluded.example" not in output


def test_every_domain_has_a_qname(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", METADATA)))
    groups = MODULE.load_groups(str(write(tmp_path, "defaults.dae", DEFAULTS)))
    output = MODULE.render(MODULE.choose_groups(channels, groups, "HK"), "HK")
    routed = []
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("full: "):
            routed.append(stripped.split('"')[1])
    for host in routed:
        assert f'qname(full: "{host}")' in output


def test_parse_manifest_master():
    body = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,URI="audio.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=1
video.m3u8
"""
    variants, media = MODULE.parse_manifest(body, "https://origin.example/master.m3u8")
    assert variants == ["https://origin.example/video.m3u8"]
    assert "https://origin.example/audio.m3u8" in media


def test_resolve_url_follows_variant_and_segments():
    def fetch(url, timeout):
        if url.endswith("master.m3u8"):
            return url, "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nvideo.m3u8\n"
        if url.endswith("video.m3u8"):
            return ("https://edge.example/video.m3u8",
                    "#EXTM3U\n#EXTINF:6,\nseg1.ts\nseg2.ts\n")
        raise AssertionError(url)

    hosts = MODULE.resolve_url("https://origin.example/master.m3u8", fetch, 5, 2, 4)
    assert {"origin.example", "edge.example"} <= hosts


def test_resolve_extra_hosts_skips_fallback():
    channels = [
        {"country_code": "US", "url": "https://us.example/master.m3u8"},
        {"country_code": "MO", "url": "https://fallback.example/master.m3u8"},
    ]
    chosen = {"us.example": "US", "fallback.example": "HK"}
    called = []

    def fetch(url, timeout):
        called.append(url)
        return ("https://edge.example/master.m3u8",
                "#EXTM3U\n#EXTINF:6,\nhttps://cdn.example/seg.ts\n")

    extra, attempted, failures = MODULE.resolve_extra_hosts(
        channels, chosen, "HK", fetch, 5, 2, 2, 2)
    assert attempted == 1
    assert failures == 0
    assert not any("fallback.example" in url for url in called)
    assert extra == {"edge.example": "US", "cdn.example": "US"}


def test_resolve_all_urls_uses_each_url():
    channels = [
        {"country_code": "US", "url": "https://us.example/a.m3u8"},
        {"country_code": "US", "url": "https://us.example/b.m3u8"},
    ]
    chosen = {"us.example": "US"}
    called = []

    def fetch(url, timeout):
        called.append(url)
        host = "a.example" if url.endswith("a.m3u8") else "b.example"
        return (f"https://{host}/manifest.m3u8",
                "#EXTM3U\n#EXTINF:6,\nseg.ts\n")

    extra, attempted, failures = MODULE.resolve_extra_hosts(
        channels, chosen, "HK", fetch, 5, 2, 1, 1, all_urls=True)
    assert attempted == 2
    assert failures == 0
    assert set(called) == {"https://us.example/a.m3u8", "https://us.example/b.m3u8"}
    assert set(extra) == {"a.example", "b.example"}


def test_chunk_budget_stays_under_the_rpcd_read_limit():
    assert MODULE.DEFAULT_MAX_BYTES < MODULE.RPC_FILE_MAX_SIZE


def test_chunk_names_increment_the_two_digit_prefix(tmp_path):
    paths = MODULE.fragment_paths(str(tmp_path / "22-iptv-routing.dae"), 3)
    assert [pathlib.Path(path).name for path in paths] == [
        "22-iptv-routing.dae", "23-iptv-routing.dae", "24-iptv-routing.dae"]


def test_chunks_cover_every_host_within_the_budget(tmp_path):
    chosen = {f"host{index:03d}.example": ("US" if index % 2 else "TW")
              for index in range(120)}
    paths = MODULE.write_fragments(str(tmp_path / "22-iptv-routing.dae"),
                                   chosen, "HK", 4000)
    assert len(paths) > 1
    rendered = ""
    for path in paths:
        text = pathlib.Path(path).read_text(encoding="utf-8")
        assert len(text.encode("utf-8")) <= 4000
        rendered += text
    for host in chosen:
        assert f'qname(full: "{host}")' in rendered
        assert f'full: "{host}"' in rendered


def test_fallback_hosts_are_not_chunked(tmp_path):
    paths = MODULE.write_fragments(
        str(tmp_path / "22-iptv-routing.dae"), {"a.example": "HK"}, "HK", 4000)
    assert len(paths) == 1
    assert pathlib.Path(paths[0]).read_text(encoding="utf-8") == f"{MODULE.GENERATED_HEADER}\n"


def test_stale_generated_chunks_are_pruned(tmp_path):
    out = str(tmp_path / "22-iptv-routing.dae")
    paths = MODULE.write_fragments(out, {f"h{index}.example": "US"
                                         for index in range(120)}, "HK", 4000)
    assert len(paths) > 1
    paths = MODULE.write_fragments(out, {"a.example": "US"}, "HK", 4000)
    assert len(paths) == 1
    assert not (tmp_path / "23-iptv-routing.dae").exists()


def test_hand_written_fragments_are_never_pruned(tmp_path):
    out = str(tmp_path / "22-iptv-routing.dae")
    MODULE.write_fragments(out, {"a.example": "US"}, "HK", 4000)
    hand_written = tmp_path / "24-iptv-routing.dae"
    hand_written.write_text('routing {\n    domain(full: "x.example") -> US\n}\n',
                            encoding="utf-8")
    MODULE.write_fragments(out, {"a.example": "US"}, "HK", 4000)
    assert hand_written.is_file()


STREAMS_METADATA = """\
- name: One
  tvg_id: One.us@SD
  country_code: US
  streams:
  - url: "https://a.example/live.m3u8"
    quality: 1080p
  - url: "https://b.example/live.m3u8"
    quality: 720p
- name: Two
  tvg_id: Two.uk@SD
  country_code: UK
  alt_urls:
  - "https://c.example/live.m3u8"
  url: "https://d.example/live.m3u8"
"""


def test_load_channels_reads_every_stream_of_a_channel(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", STREAMS_METADATA)))
    assert [(row["country_code"], MODULE.host_of(row["url"])) for row in channels] == [
        ("US", "a.example"), ("US", "b.example"),
        ("UK", "c.example"), ("UK", "d.example"),
    ]


def test_a_host_of_one_country_takes_that_country():
    channels = [
        {"country_code": "DE", "url": "https://de.example/live.m3u8"},
        {"country_code": "DE", "url": "https://de.example/other.m3u8"},
        {"country_code": "US", "url": "https://us.example/live.m3u8"},
    ]
    chosen = MODULE.choose_groups(channels, {"US", "DE"}, "HK")
    assert chosen["de.example"] == "DE"
    assert chosen["us.example"] == "US"


def test_a_host_of_several_countries_takes_the_shared_group():
    channels = [
        {"country_code": "US", "url": "https://shared.example/live.m3u8"},
        {"country_code": "DE", "url": "https://shared.example/live.m3u8"},
    ]
    assert MODULE.choose_groups(channels, {"US", "DE", "IPTV"}, "HK")["shared.example"] == "IPTV"




def test_a_country_without_a_group_takes_the_shared_group():
    channels = [{"country_code": "PL", "url": "https://pl.example/live.m3u8"}]
    assert MODULE.choose_groups(channels, {"US"}, "HK")["pl.example"] == "IPTV"


def test_shared_hosts_file_pins_hosts_and_suffixes(tmp_path):
    path = tmp_path / "iptv-shared-hosts.txt"
    path.write_text("# comment\njmp2.uk\n*.pluto.tv\n\n")
    exact, suffixes = MODULE.load_pins(str(path))
    assert exact == ["jmp2.uk"]
    assert list(suffixes) == ["pluto.tv"]
    assert MODULE.load_pins(None) == ([], {})


def test_a_suffix_rule_is_rendered_with_its_group():
    text = MODULE.render({"a.example": "US"}, "HK", (("pluto.tv", "IPTV"),))
    assert 'qname(suffix: "pluto.tv") -> googledns_iptv' in text
    assert 'suffix: "pluto.tv"' in text
    assert ") -> IPTV" in text


def test_a_host_of_a_skipped_country_is_direct_even_when_shared():
    channels = [
        {"country_code": "CN", "url": "https://shared.example/live.m3u8"},
        {"country_code": "KH", "url": "https://shared.example/live.m3u8"},
    ]
    chosen = MODULE.choose_groups(channels, {"KH", "IPTV"}, "HK",
                                  skip_countries={"CN"})
    assert chosen["shared.example"] == "direct"


def test_a_redirect_target_of_a_cn_source_is_recorded_direct(monkeypatch):
    def failing_fetch(url, timeout):
        raise OSError("final hop timed out")

    monkeypatch.setattr(MODULE, "http_fetch", failing_fetch)
    monkeypatch.setattr(MODULE, "http_redirect_host",
                        lambda url, timeout: "198.51.100.7")
    extra, attempted, failures = MODULE.resolve_extra_hosts(
        [{"country_code": "CN", "url": "https://cn.example/live.m3u8"}],
        {"cn.example": "direct"}, "HK", MODULE.http_fetch, 5, 2, 1, 1)
    assert extra == {"198.51.100.7": "direct"}
    assert failures == 1


def test_a_direct_pin_renders_a_direct_rule():
    text = MODULE.render({"198.51.100.7": "direct"}, "HK")
    assert "198.51.100.7" in text
    assert ") -> direct" in text


def test_a_direct_suffix_pin_pairs_with_alidns():
    text = MODULE.render({}, "HK", (("cctv.example", "direct"),))
    assert 'suffix: "cctv.example"' in text
    assert 'qname(suffix: "cctv.example") -> alidns' in text
    assert ") -> direct" in text


def test_group_hosts_pin_exact_and_suffix_overrides_the_catalog(tmp_path):
    path = tmp_path / "iptv-group-hosts.txt"
    path.write_text("# comment\nshared.example AE\n*.cdn.example AE\n\n")
    exact, suffixes = MODULE.load_group_pins(str(path), {"US", "AE"})
    assert exact == {"shared.example": "AE"}
    assert suffixes == {"cdn.example": "AE"}
    chosen = {"shared.example": "IPTV", "a.cdn.example": "IPTV", "other.example": "US"}
    MODULE.apply_group_pins(chosen, exact, suffixes)
    assert chosen == {
        "shared.example": "AE",
        "a.cdn.example": "AE",
        "other.example": "US",
    }


def test_group_hosts_pin_rejects_an_unknown_group(tmp_path):
    path = tmp_path / "iptv-group-hosts.txt"
    path.write_text("shared.example ZZ\n")
    try:
        MODULE.load_group_pins(str(path), {"US", "AE"})
    except SystemExit as error:
        assert "ZZ" in str(error)
    else:
        raise AssertionError("an undeclared group must fail the run")


def test_group_fragment_names_use_the_country_and_shared_layout(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    assert pathlib.Path(MODULE.group_fragment_path(out, "CA")).name == \
        "20-iptv-ca-routing.dae"
    assert pathlib.Path(MODULE.group_fragment_path(out, "IPTV")).name == \
        "20-iptv-routing.dae"
    assert pathlib.Path(MODULE.group_fragment_path(out, MODULE.DIRECT)).name == \
        "20-iptv-cn-routing.dae"


def test_group_fragments_split_by_group_and_drop_the_fallback(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    chosen = {
        "a.example": "US",
        "c.example": "CA",
        "d.example": "IPTV",
        "f.example": "direct",
        "e.example": "HK",
    }
    suffixes = (("uscdn.example", "US"), ("sharedcdn.example", "IPTV"),
                ("hksuffix.example", "HK"))
    paths = MODULE.write_group_fragments(out, chosen, "HK", 4000, suffixes,
                                         include_fallback=True)
    assert sorted(pathlib.Path(path).name for path in paths) == [
        "20-iptv-ca-routing.dae",
        "20-iptv-cn-routing.dae",
        "20-iptv-hk-routing.dae",
        "20-iptv-routing.dae",
        "20-iptv-us-routing.dae",
    ]
    us = (tmp_path / "20-iptv-us-routing.dae").read_text(encoding="utf-8")
    assert 'qname(full: "a.example") -> googledns_us' in us
    assert 'qname(suffix: "uscdn.example") -> googledns_us' in us
    shared = (tmp_path / "20-iptv-routing.dae").read_text(encoding="utf-8")
    assert 'qname(full: "d.example") -> googledns_iptv' in shared
    assert 'qname(suffix: "sharedcdn.example") -> googledns_iptv' in shared
    direct = (tmp_path / "20-iptv-cn-routing.dae").read_text(encoding="utf-8")
    assert 'qname(full: "f.example") -> alidns' in direct
    assert ") -> direct" in direct
    hk = (tmp_path / "20-iptv-hk-routing.dae").read_text(encoding="utf-8")
    assert 'qname(full: "e.example") -> googledns_hk' in hk
    assert 'qname(suffix: "hksuffix.example") -> googledns_hk' in hk
    assert ") -> HK" in hk


def test_group_fragments_prune_stale_generated_files_only(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    old = tmp_path / "22-iptv-routing.dae"
    old.write_text(f"{MODULE.GENERATED_HEADER}\n", encoding="utf-8")
    stale = tmp_path / "20-iptv-us-routing.dae"
    stale.write_text(f"{MODULE.GENERATED_HEADER}\n", encoding="utf-8")
    hand_written = tmp_path / "20-iptv-zz-routing.dae"
    hand_written.write_text('routing {\n    domain(full: "x.example") -> US\n}\n',
                            encoding="utf-8")
    MODULE.write_group_fragments(out, {"a.example": "CA"}, "HK", 4000,
                                 include_fallback=True)
    assert not old.exists()
    assert not stale.exists()
    assert hand_written.is_file()
    assert (tmp_path / "20-iptv-ca-routing.dae").is_file()


def test_group_fragments_merge_others_groups_into_one_file(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    chosen = {"a.example": "US", "b.example": "EG", "c.example": "PH"}
    paths = MODULE.write_group_fragments(
        out, chosen, "HK", 4000, include_fallback=True,
        others_groups={"EG", "PH"})
    assert sorted(pathlib.Path(path).name for path in paths) == [
        "20-iptv-others-routing.dae", "20-iptv-us-routing.dae"]
    others = (tmp_path / "20-iptv-others-routing.dae").read_text(encoding="utf-8")
    assert 'qname(full: "b.example") -> googledns_eg' in others
    assert 'qname(full: "c.example") -> googledns_ph' in others
    assert ") -> EG" in others and ") -> PH" in others


def test_major_minor_writes_only_two_files(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    chosen = {
        "a.example": "US",
        "b.example": "HK",
        "c.example": "direct",
        "d.example": "IPTV",
        "e.example": "EG",
        "f.example": "PH",
    }
    paths = MODULE.write_group_fragments(
        out, chosen, "HK", 8 * 1024 * 1024, include_fallback=True,
        others_groups={"EG", "PH"}, major_minor=True)
    assert sorted(pathlib.Path(path).name for path in paths) == [
        "20-iptv-major-routing.dae", "40-iptv-minor-routing.dae"]
    major = (tmp_path / "20-iptv-major-routing.dae").read_text(encoding="utf-8")
    assert ") -> US" in major and ") -> HK" in major
    assert ") -> direct" in major and ") -> IPTV" in major
    assert ") -> EG" not in major and ") -> PH" not in major
    minor = (tmp_path / "40-iptv-minor-routing.dae").read_text(encoding="utf-8")
    assert ") -> EG" in minor and ") -> PH" in minor
    assert ") -> US" not in minor


def test_major_minor_chunks_stay_under_the_budget(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    chosen = {f"us{index:03d}.example": "US" for index in range(160)}
    chosen.update({f"eg{index:03d}.example": "EG" for index in range(60)})
    paths = MODULE.write_group_fragments(
        out, chosen, "HK", 4000, include_fallback=True,
        others_groups={"EG"}, major_minor=True)
    names = sorted(pathlib.Path(path).name for path in paths)
    assert names[0] == "20-iptv-major-routing.dae"
    assert "21-iptv-major-routing.dae" in names
    assert "40-iptv-minor-routing.dae" in names
    rendered = ""
    for path in paths:
        text = pathlib.Path(path).read_text(encoding="utf-8")
        assert len(text.encode("utf-8")) <= 4000
        rendered += text
    for host in chosen:
        assert f'qname(full: "{host}")' in rendered


GUIDE_METADATA = """\
- name: A
  country_code: US
  url: "https://a.example/stream.m3u8"
  epg:
    site: guide-major.example
    site_id: "a"
    lang: en
- name: B
  country_code: EG
  url: "https://b.example/stream.m3u8"
  epg:
    site: guide-minor.example
    site_id: "b"
- name: C
  country_code: US
  url: "https://c.example/stream.m3u8"
  epg:
    site: guide-shared.example
- name: D
  country_code: EG
  url: "https://d.example/stream.m3u8"
  epg:
    site: guide-shared.example
"""


def test_load_channels_reads_the_guide_site(tmp_path):
    channels = MODULE.load_channels(str(write(tmp_path, "metadata.yml", GUIDE_METADATA)))
    assert channels[0]["guide_site"] == "guide-major.example"


def test_guide_pins_name_a_declared_group(tmp_path):
    pins = write(tmp_path, "guide-hosts.txt", "guide-major.example de\n")
    assert MODULE.load_guide_pins(str(pins), {"DE", "US"}) == {
        "guide-major.example": "DE"}
    with pytest.raises(SystemExit, match="no googledns_"):
        MODULE.load_guide_pins(str(pins), {"US"})


def test_guide_pins_follow_their_country_group_in_the_fragments(tmp_path):
    out = str(tmp_path / "20-iptv-routing.dae")
    paths = MODULE.write_group_fragments(
        out, {"guide-major.example": "US", "guide-minor.example": "EG"},
        "HK", 200_000, include_fallback=True,
        others_groups={"EG"}, major_minor=True)
    major = pathlib.Path(tmp_path / "20-iptv-major-routing.dae").read_text()
    minor = pathlib.Path(tmp_path / "40-iptv-minor-routing.dae").read_text()
    assert 'qname(full: "guide-major.example") -> googledns_us' in major
    assert 'qname(full: "guide-minor.example") -> googledns_us' not in major
    assert 'qname(full: "guide-minor.example") -> googledns_eg' in minor
    assert any(path.endswith("40-iptv-minor-routing.dae") for path in paths)
