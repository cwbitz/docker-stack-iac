"""Coverage for the category/country scheme in ``scripts/build_iptv_playlists.py``.

The generator reads its inputs with PyYAML, which the test interpreter does not
provide, so the module is loaded with a stub for that import; the scheme helpers
themselves are pure Python.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

import pytest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "build_iptv_playlists.py"
NAMED = ["AU", "US", "UK"]


def load_module():
    stub = types.ModuleType("yaml")
    stub.safe_load = lambda *args, **kwargs: None
    stub.safe_dump = lambda *args, **kwargs: ""
    sys.modules.setdefault("yaml", stub)
    spec = importlib.util.spec_from_file_location("build_iptv_playlists", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()


def channel(**overrides):
    base = {
        "name": "Example",
        "tvg_id": "Example.us@SD",
        "group": "Movies",
        "country": "United States",
        "country_code": "US",
        "language": "English",
        "url": "https://example.com/live.m3u8",
        "epg": {"site": "example.com", "site_id": "1", "lang": "en"},
    }
    base.update(overrides)
    return base


CANADA = channel(name="Canada Example", tvg_id="CanadaExample.ca@SD",
                 country="Canada", country_code="CA")
AFGHANISTAN = channel(name="Afghanistan Example", tvg_id="AfghanistanExample.af@SD",
                      country="Afghanistan", country_code="AF")
GEORGIA = channel(name="Georgia Example", tvg_id="GeorgiaExample.ge@SD",
                  country="Georgia", country_code="GE")


def index(*extra):
    return MODULE.CountryIndex([channel(), CANADA, AFGHANISTAN, GEORGIA, *extra])


def test_named_country_keeps_its_code_and_the_rest_falls_into_others():
    assert MODULE.country_bucket("us", NAMED) == "US"
    assert MODULE.country_bucket("IN", NAMED) == "Others"
    assert MODULE.country_bucket("", NAMED) == "Others"


def test_channel_label_prefixes_the_bracketed_country_code():
    assert MODULE.channel_label(channel(), index()) == "[US] Example"
    assert MODULE.channel_label(channel(country_code=None), index()) == "[XX] Example"


def test_upstream_country_name_in_the_channel_name_is_preserved():
    ch = channel(name="MTV (Germany)", country="Germany", country_code="DE")
    assert MODULE.channel_label(ch, index()) == "[DE] MTV (Germany)"


def test_a_country_named_at_the_end_of_the_channel_wins():
    ch = channel(name="NTD TV Canada", tvg_id="NTDTVCanada.us@East")
    countries = index()
    assert countries.code(ch) == "CA"
    assert MODULE.channel_label(ch, countries) == "[CA] NTD TV Canada"


def test_a_country_named_at_the_start_of_the_channel_wins():
    ch = channel(name="Afghanistan International", country="United Kingdom", country_code="UK")
    assert MODULE.channel_label(ch, index()) == "[AF] Afghanistan International"


def test_a_country_inside_the_name_is_not_used():
    ch = channel(name="30A Georgia Hollywood Review")
    assert MODULE.channel_label(ch, index()) == "[US] 30A Georgia Hollywood Review"


def test_a_named_feed_wins_when_the_name_has_no_country():
    ch = channel(name="Example", tvg_id="Example.ru@US", country="Russia", country_code="RU")
    countries = index()
    assert countries.code(ch) == "US"
    assert MODULE.channel_label(ch, countries) == "[US] Example"


def test_a_two_letter_feed_code_is_used_when_it_is_a_known_country():
    ch = channel(name="Example", tvg_id="Example.ru@US", country="Russia", country_code="RU")
    assert MODULE.channel_label(ch, index(channel())) == "[US] Example"


def test_a_quality_feed_does_not_identify_a_country():
    ch = channel(name="Hero", tvg_id="Hero.fi@SD", country="Finland", country_code="FI")
    assert MODULE.channel_label(ch, index()) == "[FI] Hero"


def test_unknown_feed_falls_back_to_the_channel_country():
    ch = channel(name="Example", tvg_id="Example.us@East")
    assert MODULE.channel_label(ch, index()) == "[US] Example"


def test_name_reports_the_country_the_code_resolves_to():
    ch = channel(name="NTD TV Canada", tvg_id="NTDTVCanada.us@East")
    assert index().name(ch) == "Canada"
    assert index().name(channel()) == "United States"


def test_channels_keep_their_catalog_tvg_id():
    assert MODULE.channel_tvg_id(channel()) == "Example.us@SD"
    assert MODULE.channel_tvg_id(channel(epg=None)) == "Example.us@SD"


def lineups_for(catalog, policy):
    base = [c for c in catalog
            if c.get("group") not in set(policy.get("exclude_categories") or [])]
    return base, MODULE.build_lineups(base, MODULE.CountryIndex(catalog), policy)


def test_dead_hosts_file_is_read_as_a_plain_list(tmp_path):
    path = tmp_path / "dead-hosts.txt"
    path.write_text("# Generated\n# comment\ndead.example  # misses=3 last_check=x\n"
                    "Other.Example\n")
    assert MODULE.load_dead_hosts(str(path)) == ["dead.example", "other.example"]
    assert MODULE.load_dead_hosts(str(tmp_path / "absent.txt")) == []


def test_stream_hosts_match_themselves_and_their_subdomains():
    hosts = MODULE.excluded_stream_hosts({"exclude_stream_hosts": ["amagi.tv"]})
    assert hosts == ["amagi.tv"]
    assert MODULE.host_excluded("amagi.tv", hosts)
    assert MODULE.host_excluded("amg00047.playouts.amagi.tv", hosts)
    assert not MODULE.host_excluded("notamagi.tv", hosts)


def test_invalid_stream_host_entry_is_rejected():
    with pytest.raises(SystemExit):
        MODULE.excluded_stream_hosts({"exclude_stream_hosts": ["https://amagi.tv/x"]})


def test_excluded_streams_drop_urls_and_orphan_channels():
    catalog = [
        channel(name="Keep", streams=[
            {"url": "https://amg.x.playouts.now.amagi.tv/playlist.m3u8", "quality": "1080p"},
            {"url": "https://cdn.example.com/live.m3u8", "quality": "720p"},
        ]),
        channel(name="Gone", streams=[
            {"url": "https://amg.y.playouts.now.amagi.tv/playlist.m3u8", "quality": "720p"},
        ]),
    ]
    kept = MODULE.drop_excluded_streams(catalog, ["playouts.now.amagi.tv"])
    assert [c["name"] for c in kept] == ["Keep"]
    assert [row["url"] for row in kept[0]["streams"]] == ["https://cdn.example.com/live.m3u8"]


def test_pinned_tvg_ids_resolve_exact_main_feed_and_alias():
    entries = [
        channel(tvg_id="Example.us@SD", is_main_feed=True),
        channel(tvg_id="Example.us@HD", is_main_feed=False),
        channel(tvg_id="Other.us@SD", is_main_feed=True),
    ]
    assert MODULE.pinned_tvg_ids(
        entries, {"Example.us@SD": {"streams": ["https://cdn.example/pin"]}}) == {"Example.us@SD"}
    assert MODULE.pinned_tvg_ids(
        entries, {"Example.us": {"streams": ["https://cdn.example/pin"]}}) == {"Example.us@SD"}
    assert MODULE.pinned_tvg_ids(
        entries, {"Old.us@SD": {"aliases": ["Other.us@SD"],
                               "streams": ["https://cdn.example/pin"]}}) == {"Other.us@SD"}


def test_excluded_streams_keep_a_channel_with_a_resolvable_pin():
    item = channel(streams=[
        {"url": "https://amg.x.playouts.now.amagi.tv/playlist.m3u8", "quality": "1080p"},
    ])
    kept = MODULE.drop_excluded_streams(
        [item], ["playouts.now.amagi.tv"], protected={"Example.us@SD"})
    assert len(kept) == 1
    assert kept[0]["streams"] == []


def test_excluded_streams_apply_to_the_url_shape():
    entry = channel(url="https://amg.x.playouts.now.amagi.tv/playlist.m3u8",
                    alt_urls=["https://cdn.example.com/live.m3u8"])
    kept = MODULE.drop_excluded_streams([entry], ["playouts.now.amagi.tv"])
    assert kept[0]["url"] == ""
    assert kept[0]["alt_urls"] == ["https://cdn.example.com/live.m3u8"]
    assert MODULE.stream_urls(kept[0]) == ["https://cdn.example.com/live.m3u8"]


def test_lineups_skip_excluded_categories():
    catalog = [
        channel(name="A", group="Movies"),
        channel(name="B", group="Shop"),
        channel(name="C", group="News", country_code="IN", country="India"),
    ]
    base, lineups = lineups_for(
        catalog, {"country_lineups": NAMED,
                  "country_category_lineups": {"countries": NAMED + ["Others"],
                                                "categories": "all"},
                  "exclude_categories": ["Interactive", "Shop"]})
    assert [c["name"] for c in base] == ["A", "C"]
    assert [entry[0] for entry in lineups] == ["US", "Others", "US.Movies", "Others.News"]
    assert [entry[1] for entry in lineups] == [
        "playlist-us.yml", "playlist-others.yml",
        "playlist-us-movies.yml", "playlist-others-news.yml",
    ]


def test_a_named_feed_is_bucketed_by_its_feed_country():
    catalog = [
        channel(name="Example", tvg_id="Example.ru@US", country="Russia",
                country_code="RU", group="Animation"),
        channel(name="Native", group="General"),
    ]
    _, lineups = lineups_for(catalog, {
        "country_lineups": NAMED + ["RU"],
        "country_category_lineups": {"countries": ["US"], "categories": "all"},
    })
    profiles = [entry[0] for entry in lineups]
    assert profiles == ["US", "US.General", "US.Animation"]
    assert lineups[2][2][0]["name"] == "Example"


def test_country_then_country_category_lineups_are_written():
    catalog = [
        channel(name="A", group="Movies", country_code="US"),
        channel(name="B", group="Movies", country_code="FR"),
        channel(name="C", group="Movies", country_code="UK"),
    ]
    _, lineups = lineups_for(catalog, {
        "country_lineups": NAMED,
        "country_category_lineups": {"countries": NAMED + ["Others"],
                                      "categories": "all"},
    })
    assert [entry[0] for entry in lineups] == [
        "US", "UK", "Others",
        "US.Movies", "UK.Movies", "Others.Movies",
    ]
    assert [entry[1] for entry in lineups] == [
        "playlist-us.yml", "playlist-uk.yml", "playlist-others.yml",
        "playlist-us-movies.yml", "playlist-uk-movies.yml", "playlist-others-movies.yml",
    ]
    assert [len(entry[2]) for entry in lineups] == [1, 1, 1, 1, 1, 1]
    assert lineups[3][2][0]["name"] == "A"
    assert lineups[4][2][0]["name"] == "C"
    assert lineups[5][2][0]["name"] == "B"


def test_all_countries_get_a_country_only_lineup():
    catalog = [
        channel(name="A", country_code="US", country="United States"),
        channel(name="B", country_code="FR", country="France"),
        channel(name="C", country_code="UK", country="United Kingdom"),
        channel(name="D", country_code="XX", country="Unknown"),
    ]
    _, lineups = lineups_for(catalog, {"country_lineups": "all"})
    assert [entry[0] for entry in lineups] == ["FR", "UK", "US", "Others"]
    assert [entry[1] for entry in lineups] == [
        "playlist-fr.yml", "playlist-uk.yml", "playlist-us.yml", "playlist-others.yml"]
    assert all("." not in entry[0] for entry in lineups)


def test_all_countries_keep_categories_only_for_the_listed_buckets():
    catalog = [
        channel(name="A", group="News", country_code="US", country="United States"),
        channel(name="B", group="News", country_code="FR", country="France"),
    ]
    _, lineups = lineups_for(
        catalog, {"country_lineups": "all",
                  "country_category_lineups": {"countries": ["US"], "categories": "all"}})
    assert [entry[0] for entry in lineups] == ["FR", "US", "US.News"]


def test_category_lineups_keep_only_the_selected_categories():
    catalog = [
        channel(name="A", group="News", country_code="US"),
        channel(name="B", group="Movies", country_code="US"),
        channel(name="C", group="Kids", country_code="US"),
        channel(name="D", group="Kids", country_code="US"),
        channel(name="E", group="Kids", country_code="US"),
        channel(name="F", group="Kids", country_code="US"),
        channel(name="G", group="Kids", country_code="US"),
    ]
    _, lineups = lineups_for(catalog, {
        "country_lineups": "all",
        "country_category_lineups": {"countries": ["US"], "categories": ["kids"]},
    })
    assert [entry[0] for entry in lineups] == ["US", "US.Kids"]
    assert [entry[1] for entry in lineups] == ["playlist-us.yml", "playlist-us-kids.yml"]


def test_category_names_are_case_insensitive():
    catalog = [channel(name=f"K{i}", group="Kids", country_code="US") for i in range(5)]
    _, lineups = lineups_for(catalog, {
        "country_lineups": "all",
        "country_category_lineups": {"countries": ["US"], "categories": ["KiDs"]},
    })
    assert [entry[0] for entry in lineups] == ["US", "US.Kids"]


def test_category_lineups_need_the_category_mapping():
    catalog = [channel(name="A", group="News", country_code="US")]
    _, lineups = lineups_for(catalog, {"country_lineups": NAMED})
    assert [entry[0] for entry in lineups] == ["US"]


def test_an_unknown_category_fails():
    catalog = [channel(name="A", group="News", country_code="US")]
    with pytest.raises(SystemExit, match="unknown categories: Kidz"):
        lineups_for(catalog, {
            "country_lineups": "all",
            "country_category_lineups": {"countries": ["US"], "categories": ["Kidz"]},
        })


def test_legacy_category_country_list_is_rejected():
    catalog = [channel(name="A", group="News", country_code="US")]
    with pytest.raises(SystemExit, match="must be a mapping"):
        lineups_for(catalog, {"country_lineups": "all", "country_category_lineups": ["US"]})


def test_renamed_policy_keys_fail_loudly():
    catalog = [channel(name="A", group="News", country_code="US")]
    with pytest.raises(SystemExit, match="now 'country_lineups'"):
        lineups_for(catalog, {"lineup_countries": "all"})
    with pytest.raises(SystemExit, match="now 'country_category_lineups'"):
        lineups_for(catalog, {
            "lineup_category_countries": {"countries": ["US"], "categories": "all"},
        })


def test_prune_generated_clears_the_old_layout_and_stale_files(tmp_path):
    provider = tmp_path / "provider"
    playlist_dir = provider / "playlists"
    playlist_dir.mkdir(parents=True)
    marker = MODULE.GENERATED_MARKER + "\n"
    old = provider / "playlist-us.yml"
    old.write_text(marker + "channels:\n", encoding="utf-8")
    hand_written = provider / "playlist-notes.yml"
    hand_written.write_text("# operator note\n", encoding="utf-8")
    kept = playlist_dir / "playlist-us.yml"
    kept.write_text(marker + "channels:\n", encoding="utf-8")
    stale = playlist_dir / "playlist-old.yml"
    stale.write_text(marker + "channels:\n", encoding="utf-8")
    MODULE.prune_generated(str(provider), str(playlist_dir), {"playlist-us.yml"})
    assert not old.exists()
    assert hand_written.exists()
    assert kept.exists()
    assert not stale.exists()


def test_prune_generated_cleans_the_legacy_playlist_directory(tmp_path):
    provider = tmp_path / "provider"
    legacy = provider / "playlist"
    legacy.mkdir(parents=True)
    marker = MODULE.GENERATED_MARKER + "\n"
    generated = legacy / "playlist-us.yml"
    generated.write_text(marker + "channels:\n", encoding="utf-8")
    note = legacy / "playlist-notes.yml"
    note.write_text("# operator note\n", encoding="utf-8")
    MODULE.prune_generated(str(provider), str(provider / "playlists"), set())
    assert not generated.exists()
    assert note.exists()
    assert legacy.exists()


def test_prune_generated_removes_an_empty_legacy_directory(tmp_path):
    provider = tmp_path / "provider"
    legacy = provider / "playlist"
    legacy.mkdir(parents=True)
    (legacy / "playlist-us.yml").write_text(
        MODULE.GENERATED_MARKER + "\nchannels:\n", encoding="utf-8")
    MODULE.prune_generated(str(provider), str(provider / "playlists"), set())
    assert not legacy.exists()


def test_rewrite_url_uses_the_longest_referer_prefix():
    referer_map = {
        "proxy_base": "http://iptv-referer",
        "mappings": [
            {"id": "host", "prefix": "https://example.com/", "scheme": "https",
             "host": "example.com", "path": "", "referer": "https://example.com/"},
            {"id": "live", "prefix": "https://example.com/live/", "scheme": "https",
             "host": "example.com", "path": "/live/", "referer": "https://example.com/"},
        ],
    }
    assert MODULE.rewrite_url("https://example.com/live/ch.m3u8", referer_map) == \
        "http://iptv-referer/live/ch.m3u8"
    assert MODULE.rewrite_url("https://example.com/other.m3u8", referer_map) == \
        "http://iptv-referer/host/other.m3u8"
    assert MODULE.rewrite_url("https://unmapped.example/x.m3u8", referer_map) == \
        "https://unmapped.example/x.m3u8"
    assert MODULE.rewrite_url("https://example.com/live/ch.m3u8", {"proxy_base": "", "mappings": []}) == \
        "https://example.com/live/ch.m3u8"


def test_every_country_list_holds_exactly_its_own_channels():
    catalog = [
        channel(name="A", country_code="US", country="United States"),
        channel(name="B", country_code="FR", country="France"),
        channel(name="C", country_code="FR", country="France"),
    ]
    _, lineups = lineups_for(catalog, {"country_lineups": "all"})
    assert [entry[0] for entry in lineups] == ["FR", "US"]
    assert [entry[1] for entry in lineups] == [
        "playlist-fr.yml", "playlist-us.yml"]
    assert [len(entry[2]) for entry in lineups] == [2, 1]


def test_every_country_and_category_list_holds_its_own_channels():
    catalog = [
        channel(name="K", group="Kids", country_code="TW", country="Taiwan"),
    ]
    _, lineups = lineups_for(catalog, {
        "country_lineups": "all",
        "country_category_lineups": {"countries": ["TW"], "categories": ["Kids"]},
    })
    assert [entry[0] for entry in lineups] == ["TW", "TW.Kids"]
    assert [entry[1] for entry in lineups] == [
        "playlist-tw.yml", "playlist-tw-kids.yml"]
    assert [len(entry[2]) for entry in lineups] == [1, 1]


def test_natural_key_sorts_digit_runs_numerically():
    names = ["CCTV 1", "CCTV 12", "CCTV 16", "CCTV 4", "CCTV 4K", "CCTV 5+", "CCTV 2"]
    assert sorted(names, key=MODULE.natural_key) == [
        "CCTV 1", "CCTV 2", "CCTV 4", "CCTV 4K", "CCTV 5+", "CCTV 12", "CCTV 16"]


def test_channel_sort_key_groups_by_country_then_name():
    countries = index()
    items = [
        channel(name="Zulu", tvg_id="Zulu.us@SD"),
        channel(name="Bravo", tvg_id="Bravo.gb@SD", country="United Kingdom",
                country_code="UK"),
        channel(name="CCTV 12", tvg_id="CCTV12.cn@SD", country="China",
                country_code="CN"),
        channel(name="Alpha", tvg_id="Alpha.us@SD"),
    ]
    ordered = sorted(items, key=lambda item: MODULE.channel_sort_key(item, countries))
    assert [MODULE.channel_label(item, countries) for item in ordered] == [
        "[CN] CCTV 12", "[UK] Bravo", "[US] Alpha", "[US] Zulu"]


def test_supported_stream_accepts_only_http_schemes():
    assert MODULE.supported_stream("https://example.com/live.m3u8")
    assert MODULE.supported_stream("HTTP://example.com/live")
    assert not MODULE.supported_stream("rtmp://example.com/live")
    assert not MODULE.supported_stream("srt://192.0.2.1:4001")
    assert not MODULE.supported_stream("")
    assert not MODULE.supported_stream(None)


def test_slug_normalizes_category_names():
    assert MODULE.slug("Movies") == "movies"
    assert MODULE.slug("Public Service") == "public-service"
    assert MODULE.slug("Others") == "others"


def test_write_playlist_emits_the_fallback_streams_after_the_primary(tmp_path):
    item = channel(alt_urls=["https://example.com/backup.m3u8",
                             "https://example.com/live.m3u8",
                             "https://example.com/backup.m3u8"])
    path = tmp_path / "playlist-us.yml"
    MODULE.write_playlist(str(path), [item], ["# generated"], index())
    text = path.read_text(encoding="utf-8")
    assert text.count("alt_urls:") == 1
    assert text.index("alt_urls:") > text.index('    url: "https://example.com/live.m3u8"')
    assert text.count("- \"https://example.com/backup.m3u8\"") == 1


def test_write_playlist_omits_alt_urls_without_fallbacks(tmp_path):
    path = tmp_path / "playlist-us.yml"
    MODULE.write_playlist(str(path), [channel()], ["# generated"], index())
    assert "alt_urls" not in path.read_text(encoding="utf-8")


def test_fallback_urls_are_referer_rewritten_and_deduplicated():
    referer_map = {
        "proxy_base": "http://iptv-referer",
        "mappings": [
            {"id": "host", "prefix": "https://example.com/", "scheme": "https",
             "host": "example.com", "path": "", "referer": "https://example.com/"},
        ],
    }
    item = channel(alt_urls=["https://example.com/backup.m3u8",
                             "rtmp://example.com/skip",
                             "https://example.com/live.m3u8"])
    assert MODULE.fallback_urls(item, referer_map) == [
        "http://iptv-referer/host/backup.m3u8",
    ]


def test_stream_selection_prefers_a_domain_host_then_quality_then_no_geo():
    item = channel(streams=[
        {"url": "http://192.0.2.10:8000/live", "quality": "1080p", "labels": []},
        {"url": "https://cdn.example/mid.m3u8", "quality": "720p", "labels": ["Geo-blocked"]},
        {"url": "https://cdn.example/best.m3u8", "quality": "1080p", "labels": []},
    ])
    assert MODULE.select_stream_urls(item) == [
        "https://cdn.example/best.m3u8",
        "https://cdn.example/mid.m3u8",
        "http://192.0.2.10:8000/live",
    ]


def test_stream_selection_keeps_the_declared_order_for_equal_streams():
    item = channel(streams=[
        {"url": "https://a.example/live.m3u8", "quality": "1080p", "labels": []},
        {"url": "https://b.example/live.m3u8", "quality": "1080p", "labels": []},
    ])
    assert MODULE.select_stream_urls(item) == [
        "https://a.example/live.m3u8", "https://b.example/live.m3u8"]


def test_a_channel_with_streams_writes_the_selected_primary(tmp_path):
    item = channel(streams=[
        {"url": "http://192.0.2.10:8000/live", "quality": "1080p", "labels": []},
        {"url": "https://cdn.example/live.m3u8", "quality": "720p", "labels": []},
    ])
    path = tmp_path / "playlist-us.yml"
    MODULE.write_playlist(str(path), [item], ["# generated"], index())
    text = path.read_text(encoding="utf-8")
    assert '    url: "https://cdn.example/live.m3u8"' in text
    assert '      - "http://192.0.2.10:8000/live"' in text


def test_is_domain_url_distinguishes_hosts_from_addresses():
    assert MODULE.is_domain_url("https://cdn.example/live.m3u8")
    assert not MODULE.is_domain_url("http://192.0.2.10:8000/live")
    assert not MODULE.is_domain_url("http://[2001:db8::1]/live")
    assert not MODULE.is_domain_url("")


def test_stream_override_is_prepended_even_when_the_catalog_stream_ranks_higher():
    item = channel(streams=[
        {"url": "https://cdn.example/1080p.m3u8", "quality": "1080p", "labels": []},
    ])
    MODULE.apply_stream_overrides(
        [item], {"Example.us@SD": {"streams": ["http://192.0.2.20/live.m3u8"],
                                   "replace": False}})
    assert MODULE.select_stream_urls(item) == [
        "http://192.0.2.20/live.m3u8",
        "https://cdn.example/1080p.m3u8",
    ]


def test_stream_override_keeps_its_declared_order():
    item = channel(streams=[])
    MODULE.apply_stream_overrides(
        [item], {"Example.us@SD": {"streams": [
            "http://192.0.2.21/first.m3u8",
            "https://cdn.example/second.m3u8",
        ], "replace": True}})
    assert MODULE.select_stream_urls(item) == [
        "http://192.0.2.21/first.m3u8",
        "https://cdn.example/second.m3u8",
    ]


def test_stream_override_replace_drops_the_catalog_streams():
    item = channel(streams=[
        {"url": "https://cdn.example/dead.m3u8", "quality": "1080p", "labels": []},
    ])
    MODULE.apply_stream_overrides(
        [item], {"Example.us@SD": {"streams": ["http://192.0.2.22/live.m3u8"],
                                   "replace": True}})
    assert MODULE.stream_urls(item) == ["http://192.0.2.22/live.m3u8"]


def test_stream_override_rejects_an_unknown_channel_id():
    with pytest.raises(SystemExit, match="absent from metadata.yml"):
        MODULE.apply_stream_overrides(
            [channel()], {"Missing.us@SD": {"streams": ["https://example.com/x.m3u8"],
                                            "replace": False}})


def test_stream_override_non_strict_skips_an_unknown_channel_id(capsys):
    item = channel()
    MODULE.apply_stream_overrides(
        [item], {"Missing.us@SD": {"streams": ["https://example.com/x.m3u8"],
                                   "replace": False}}, strict=False)
    assert "streams" not in item
    assert MODULE.stream_urls(item) == ["https://example.com/live.m3u8"]
    assert "Missing.us@SD" in capsys.readouterr().err


def test_load_stream_overrides_accepts_the_three_entry_shapes(tmp_path, monkeypatch):
    path = tmp_path / "stream-overrides.yml"
    path.write_text("overrides: {}\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "overrides": {
            "A.us@SD": "https://example.com/a.m3u8",
            "B.us@SD": ["https://example.com/b.m3u8", "https://example.com/b2.m3u8"],
            "C.us@SD": {"streams": ["https://example.com/c.m3u8"], "replace": True},
        }
    })
    assert MODULE.load_stream_overrides(str(path)) == {
        "A.us@SD": {"streams": ["https://example.com/a.m3u8"], "replace": False,
                    "fallback_to_original": True, "aliases": []},
        "B.us@SD": {"streams": ["https://example.com/b.m3u8",
                                "https://example.com/b2.m3u8"], "replace": False,
                    "fallback_to_original": True, "aliases": []},
        "C.us@SD": {"streams": ["https://example.com/c.m3u8"], "replace": True,
                    "fallback_to_original": True, "aliases": []},
    }


def test_load_stream_overrides_rejects_a_non_http_stream(tmp_path, monkeypatch):
    path = tmp_path / "stream-overrides.yml"
    path.write_text("overrides: {}\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "overrides": {"A.us@SD": "rtmp://example.com/live"}})
    with pytest.raises(SystemExit, match="non-HTTP"):
        MODULE.load_stream_overrides(str(path))


def test_load_stream_overrides_carries_lifecycle_metadata(tmp_path, monkeypatch):
    path = tmp_path / "stream-overrides.yml"
    path.write_text("overrides: {}\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "overrides": {
            "A.us@SD": {
                "streams": ["https://example.com/a.m3u8"],
                "reason": "catalog 404",
                "verified_at": "2026-11-01",
                "review_after": "2027-01-31",
                "expected_name": "A",
                "expected_group": "News",
                "aliases": ["A.us@HD"],
            },
        }
    })
    entry = MODULE.load_stream_overrides(str(path))["A.us@SD"]
    assert entry["reason"] == "catalog 404"
    assert entry["verified_at"] == "2026-11-01"
    assert entry["review_after"] == "2027-01-31"
    assert entry["expected_name"] == "A"
    assert entry["expected_group"] == "News"
    assert entry["aliases"] == ["A.us@HD"]


def test_load_stream_overrides_rejects_an_invalid_review_date(tmp_path, monkeypatch):
    path = tmp_path / "stream-overrides.yml"
    path.write_text("overrides: {}\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "overrides": {"A.us@SD": {"streams": ["https://example.com/a.m3u8"],
                                  "review_after": "soon"}}})
    with pytest.raises(SystemExit, match="invalid review_after date"):
        MODULE.load_stream_overrides(str(path))


def test_a_channel_key_resolves_to_the_catalog_main_feed():
    main = channel(tvg_id="Example.us@SD", is_main_feed=True, streams=[])
    other = channel(tvg_id="Example.us@West", is_main_feed=False, streams=[])
    report = {}
    MODULE.apply_stream_overrides(
        [main, other],
        {"Example.us": {"streams": ["http://192.0.2.30/live.m3u8"]}},
        report=report)
    assert MODULE.stream_urls(main) == ["http://192.0.2.30/live.m3u8"]
    assert other["streams"] == []
    assert report["resolved"] == [
        {"declared": "Example.us", "tvg_id": "Example.us@SD", "via": "main_feed"}]


def test_an_alias_resolves_a_renamed_feed():
    item = channel(tvg_id="Example.us@HD", is_main_feed=True, streams=[])
    report = {}
    MODULE.apply_stream_overrides(
        [item],
        {"Example.us@SD": {"streams": ["http://192.0.2.31/live.m3u8"],
                           "aliases": ["Example.us@HD"]}},
        report=report)
    assert MODULE.stream_urls(item) == ["http://192.0.2.31/live.m3u8"]
    assert report["resolved"] == [
        {"declared": "Example.us@SD", "tvg_id": "Example.us@HD", "via": "alias"}]


def test_an_ambiguous_channel_key_is_reported_and_skipped(capsys):
    first = channel(tvg_id="Example.us@East", is_main_feed=False, streams=[])
    second = channel(tvg_id="Example.us@West", is_main_feed=False, streams=[])
    report = {}
    MODULE.apply_stream_overrides(
        [first, second],
        {"Example.us": {"streams": ["http://192.0.2.32/live.m3u8"]}},
        strict=False, report=report)
    assert report["ambiguous"] == ["Example.us"]
    assert first["streams"] == [] and second["streams"] == []
    assert "several feeds" in capsys.readouterr().err


def test_a_strict_run_rejects_an_ambiguous_channel_key():
    first = channel(tvg_id="Example.us@East", is_main_feed=False, streams=[])
    second = channel(tvg_id="Example.us@West", is_main_feed=False, streams=[])
    with pytest.raises(SystemExit, match="several feeds"):
        MODULE.apply_stream_overrides(
            [first, second],
            {"Example.us": {"streams": ["http://192.0.2.32/live.m3u8"]}})


def test_the_report_records_identity_drift_and_expiry(capsys):
    item = channel(name="Renamed", group="News", streams=[])
    report = {}
    MODULE.apply_stream_overrides(
        [item],
        {"Example.us@SD": {"streams": ["http://192.0.2.33/live.m3u8"],
                           "expected_name": "Example",
                           "expected_group": "Movies",
                           "review_after": "2000-01-01"}},
        report=report)
    assert report["identity_changed"] == [
        {"tvg_id": "Example.us@SD", "expected_name": "Example",
         "actual_name": "Renamed"},
        {"tvg_id": "Example.us@SD", "expected_group": "Movies",
         "actual_group": "News"},
    ]
    assert report["expired"] == ["Example.us@SD"]
    assert "review date" in capsys.readouterr().err


def test_a_dead_pin_is_skipped_and_the_catalog_stays():
    item = channel(streams=[
        {"url": "https://cdn.example/live.m3u8", "quality": "1080p", "labels": []},
    ])
    report = {}
    MODULE.apply_stream_overrides(
        [item],
        {"Example.us@SD": {"streams": ["http://192.0.2.34/live.m3u8"]}},
        report=report,
        dead_urls={"http://192.0.2.34/live.m3u8"})
    assert MODULE.stream_urls(item) == ["https://cdn.example/live.m3u8"]
    assert report["dead_pins"] == [
        {"tvg_id": "Example.us@SD", "url": "http://192.0.2.34/live.m3u8"}]


def test_a_replace_pin_falls_back_to_the_catalog_when_all_pins_are_dead():
    item = channel(streams=[
        {"url": "https://cdn.example/live.m3u8", "quality": "1080p", "labels": []},
    ])
    report = {}
    MODULE.apply_stream_overrides(
        [item],
        {"Example.us@SD": {"streams": ["http://192.0.2.35/live.m3u8"],
                           "replace": True}},
        report=report,
        dead_urls={"http://192.0.2.35/live.m3u8"})
    assert MODULE.stream_urls(item) == ["https://cdn.example/live.m3u8"]
    assert report["fallback_to_original"] == ["Example.us@SD"]


def test_a_replace_pin_can_refuse_the_catalog_fallback():
    item = channel(streams=[
        {"url": "https://cdn.example/live.m3u8", "quality": "1080p", "labels": []},
    ])
    MODULE.apply_stream_overrides(
        [item],
        {"Example.us@SD": {"streams": ["http://192.0.2.36/live.m3u8"],
                           "replace": True, "fallback_to_original": False}},
        dead_urls={"http://192.0.2.36/live.m3u8"})
    assert item["streams"] == []


def test_load_stream_health_reads_the_dead_urls(tmp_path, monkeypatch):
    path = tmp_path / MODULE.STREAM_HEALTH
    path.write_text("health: placeholder\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "generated_at": "2026-12-01T00:00:00+00:00",
        "dead_streams": [{"tvg_id": "Example.us@SD",
                          "url": "http://192.0.2.50/live.m3u8",
                          "error": "HTTP 404", "checked_at": "2026-12-01T00:00:00+00:00"}],
    })
    health = MODULE.load_stream_health(str(path))
    assert health["dead_urls"] == {"http://192.0.2.50/live.m3u8"}
    assert health["generated_at"] == "2026-12-01T00:00:00+00:00"
    assert health["stale"] is False


def test_a_stale_stream_health_report_is_ignored(tmp_path, monkeypatch, capsys):
    path = tmp_path / MODULE.STREAM_HEALTH
    path.write_text("health: placeholder\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "generated_at": "2020-01-01T00:00:00+00:00",
        "dead_streams": [{"tvg_id": "Example.us@SD",
                          "url": "http://192.0.2.51/live.m3u8"}],
    })
    health = MODULE.load_stream_health(str(path))
    assert health["dead_urls"] == set()
    assert health["stale"] is True
    assert "older than" in capsys.readouterr().err


def test_an_absent_stream_health_report_is_empty(tmp_path):
    health = MODULE.load_stream_health(str(tmp_path / "absent.yml"))
    assert health == {"dead_urls": set(), "generated_at": "", "stale": False}


def test_dead_catalog_urls_drop_the_stream_and_keep_the_rest():
    item = channel(streams=[
        {"url": "https://cdn.example/dead.m3u8", "quality": "1080p", "labels": []},
        {"url": "https://cdn.example/live.m3u8", "quality": "720p", "labels": []},
    ])
    kept = MODULE.drop_dead_streams([item], {"https://cdn.example/dead.m3u8"})
    assert [row["url"] for row in kept[0]["streams"]] == [
        "https://cdn.example/live.m3u8"]
    assert [row["url"] for row in item["streams"]] == [
        "https://cdn.example/dead.m3u8", "https://cdn.example/live.m3u8"]


def test_a_channel_with_only_dead_streams_is_dropped():
    item = channel(streams=[
        {"url": "https://cdn.example/dead.m3u8", "quality": "1080p", "labels": []},
    ])
    assert MODULE.drop_dead_streams([item], {"https://cdn.example/dead.m3u8"}) == []


def test_a_channel_with_only_dead_streams_is_kept_for_a_resolvable_pin():
    item = channel(streams=[
        {"url": "https://cdn.example/dead.m3u8", "quality": "1080p", "labels": []},
    ])
    kept = MODULE.drop_dead_streams(
        [item], {"https://cdn.example/dead.m3u8"}, protected={"Example.us@SD"})
    assert len(kept) == 1
    assert kept[0]["streams"] == []


def test_dead_catalog_urls_apply_to_the_url_shape():
    item = channel(url="https://cdn.example/dead.m3u8",
                   alt_urls=["https://cdn.example/live.m3u8"])
    kept = MODULE.drop_dead_streams([item], {"https://cdn.example/dead.m3u8"})
    assert kept[0]["url"] == ""
    assert kept[0]["alt_urls"] == ["https://cdn.example/live.m3u8"]
    assert MODULE.stream_urls(kept[0]) == ["https://cdn.example/live.m3u8"]


def test_dead_catalog_urls_leave_an_operator_pin_alone():
    item = channel(streams=[
        {"url": "https://cdn.example/live.m3u8", "quality": "1080p", "labels": []},
    ])
    kept = MODULE.drop_dead_streams([item], {"https://cdn.example/pin.m3u8"})
    MODULE.apply_stream_overrides(
        kept, {"Example.us@SD": {"streams": ["https://cdn.example/pin.m3u8"]}})
    assert MODULE.stream_urls(kept[0]) == [
        "https://cdn.example/pin.m3u8", "https://cdn.example/live.m3u8"]


def test_load_referer_map_carries_the_tls_flags(tmp_path, monkeypatch):
    path = tmp_path / "referers.yml"
    path.write_text("mappings: []\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "proxy_base": "http://nginx-iptv",
        "mappings": [{"id": "edge", "scheme": "https", "host": "edge.example",
                      "path": "/out/", "user_agent": "Edge/1.0",
                      "sni": False, "proxy": True}],
    })
    mapping = MODULE.load_referer_map(str(path))["mappings"][0]
    assert mapping["sni"] is False
    assert mapping["proxy"] is True
    assert mapping["prefix"] == "https://edge.example/out/"


def test_load_override_audit_reads_the_dead_urls(tmp_path, monkeypatch):
    path = tmp_path / "stream-overrides-audit.yml"
    path.write_text("audit: placeholder\n", encoding="utf-8")
    monkeypatch.setattr(MODULE.yaml, "safe_load", lambda *args, **kwargs: {
        "generated_at": "2026-11-25T00:00:00+00:00",
        "dead_pins": [{"tvg_id": "Example.us@SD",
                       "url": "http://192.0.2.37/live.m3u8"}],
    })
    audit = MODULE.load_override_audit(str(path))
    assert audit["dead_urls"] == {"http://192.0.2.37/live.m3u8"}
    assert audit["generated_at"] == "2026-11-25T00:00:00+00:00"


def test_write_override_report_records_the_run(tmp_path, monkeypatch):
    captured = {}
    monkeypatch.setattr(
        MODULE.yaml, "safe_dump",
        lambda payload, handle, **kwargs: captured.update(payload))
    report = {"pins": 2, "applied": 1, "missing": ["Gone.us@SD"],
              "expired": [], "identity_changed": [], "dead_pins": [],
              "fallback_to_original": [], "ambiguous": [], "resolved": []}
    path = MODULE.write_override_report(str(tmp_path), report)
    assert captured["pins"] == 2
    assert captured["missing"] == ["Gone.us@SD"]
    assert captured["generated_at"]
    assert open(path, encoding="utf-8").readline() == MODULE.GENERATED_MARKER + "\n"


def test_write_override_report_removes_a_stale_file(tmp_path):
    path = tmp_path / MODULE.OVERRIDES_REPORT
    path.write_text("pins: 1\n", encoding="utf-8")
    assert MODULE.write_override_report(str(tmp_path), {"pins": 0}) == ""
    assert not path.exists()


def test_load_epg_exclude_sites_normalizes_and_rejects_bad_entries():
    assert MODULE.load_epg_exclude_sites(
        {"epg_exclude_sites": ["Example.COM.", "other.tv"]}) == [
        "example.com", "other.tv"]
    with pytest.raises(SystemExit, match="invalid epg_exclude_sites"):
        MODULE.load_epg_exclude_sites({"epg_exclude_sites": ["bad/site"]})


def test_country_override_wins_over_a_brand_country_word():
    item = channel(name="NTD TV China", tvg_id="NTDTVChina.us@SD",
                   country="United States", country_code="US")
    index = MODULE.CountryIndex([item, channel()], {"NTDTVChina.us@SD": "US"})
    assert index.code(item) == "US"
    assert index.name(item) == "United States"


def test_country_overrides_reject_an_unknown_channel_id():
    with pytest.raises(SystemExit, match="absent from metadata.yml"):
        MODULE.load_country_overrides(
            {"country_overrides": {"Missing.us@SD": "US"}}, [channel()])


def test_country_overrides_reject_an_unknown_country_code():
    with pytest.raises(SystemExit, match="unknown country codes"):
        MODULE.load_country_overrides(
            {"country_overrides": {"Example.us@SD": "ZZ"}}, [channel()])



def test_load_epg_exclude_sites_normalizes_the_list():
    assert MODULE.load_epg_exclude_sites({
        "epg_exclude_sites": ["AlexaStream.Kanal8.mk", " example.com. "],
    }) == ["alexastream.kanal8.mk", "example.com"]


def test_load_epg_exclude_sites_rejects_an_invalid_slug():
    with pytest.raises(SystemExit):
        MODULE.load_epg_exclude_sites({"epg_exclude_sites": ["not a site"]})


def _stream_entry(tvg_id, urls):
    return {"tvg_id": tvg_id, "name": tvg_id,
            "streams": [{"url": url, "quality": None, "labels": []}
                        for url in urls]}


def test_dedupe_keeps_the_url_on_the_entry_without_an_alternative():
    pinned = _stream_entry("DiscoveryChannel.uk@UK",
                           ["http://192.0.2.40/live.m3u8",
                            "http://192.0.2.41/backup.m3u8"])
    only = _stream_entry("DiscoveryChannelMiddleEastAfrica.us@SD",
                         ["http://192.0.2.40/live.m3u8"])
    MODULE.dedupe_stream_urls([pinned, only])
    assert MODULE.stream_urls(only) == ["http://192.0.2.40/live.m3u8"]
    assert MODULE.stream_urls(pinned) == ["http://192.0.2.41/backup.m3u8"]


def test_dedupe_prefers_the_higher_feed_quality_when_both_have_one_stream():
    sd = _stream_entry("CCTV1.cn@SD", ["http://192.0.2.42/live.m3u8"])
    hd = _stream_entry("CCTV1.cn@HD", ["http://192.0.2.42/live.m3u8"])
    MODULE.dedupe_stream_urls([sd, hd])
    assert MODULE.stream_urls(hd) == ["http://192.0.2.42/live.m3u8"]
    assert MODULE.stream_urls(sd) == []


def test_dedupe_leaves_a_unique_url_alone():
    first = _stream_entry("A.us@SD", ["http://192.0.2.43/a.m3u8"])
    second = _stream_entry("B.us@SD", ["http://192.0.2.43/b.m3u8"])
    MODULE.dedupe_stream_urls([first, second])
    assert MODULE.stream_urls(first) == ["http://192.0.2.43/a.m3u8"]
    assert MODULE.stream_urls(second) == ["http://192.0.2.43/b.m3u8"]


def test_dedupe_promotes_the_alternative_for_the_url_shape():
    pinned = {"tvg_id": "A.us@SD", "url": "http://192.0.2.44/live.m3u8",
              "alt_urls": ["http://192.0.2.45/backup.m3u8"]}
    only = {"tvg_id": "B.us@SD", "url": "http://192.0.2.44/live.m3u8"}
    MODULE.dedupe_stream_urls([pinned, only])
    assert pinned["url"] == "http://192.0.2.45/backup.m3u8"
    assert pinned["alt_urls"] == []
    assert only["url"] == "http://192.0.2.44/live.m3u8"


def test_main_rejects_the_operator_config_directory_as_out_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        "build_iptv_playlists.py",
        "--metadata", str(tmp_path / "metadata.yml"),
        "--policy", str(tmp_path / "playlist-policy.yml"),
        "--out-dir", str(tmp_path),
        "--epg-out", str(tmp_path / "channels.yml"),
    ])
    with pytest.raises(SystemExit):
        MODULE.main()


def test_dedupe_display_names_keeps_the_matching_feed():
    entries = [
        {"tvg_id": "AMCLatinAmerica.us@SD", "name": "AMC Latin America",
         "country_code": "US", "languages": [], "streams": [{"url": "u1"}]},
        {"tvg_id": "AMCLatinAmerica.us@Panregional", "name": "AMC Latin America",
         "country_code": "US", "languages": ["spa"],
         "streams": [{"url": "u2"}, {"url": "u3"}]},
        {"tvg_id": "Cinemax.us@West", "name": "Cinemax West",
         "country_code": "US", "languages": ["eng"], "streams": [{"url": "u4"}]},
        {"tvg_id": "ApnaPunjabTV.ca@SD", "name": "Apna Punjab TV",
         "country_code": "IN", "languages": ["hin"], "streams": [{"url": "u5"}]},
        {"tvg_id": "ApnaPunjabTV.in@SD", "name": "Apna Punjab TV",
         "country_code": "IN", "languages": ["pan"], "streams": [{"url": "u6"}]},
    ]
    kept = MODULE.dedupe_display_names(entries)
    assert [entry["tvg_id"] for entry in kept] == [
        "AMCLatinAmerica.us@Panregional", "Cinemax.us@West", "ApnaPunjabTV.in@SD"]


def test_dedupe_display_names_prefers_a_live_entry():
    entries = [
        {"tvg_id": "AMCLatinAmerica.us@Panregional", "name": "AMC Latin America",
         "country_code": "US", "languages": ["spa"], "streams": []},
        {"tvg_id": "AMCLatinAmerica.us@SD", "name": "AMC Latin America",
         "country_code": "US", "languages": [], "streams": [{"url": "u1"}]},
    ]
    kept = MODULE.dedupe_display_names(entries)
    assert [entry["tvg_id"] for entry in kept] == ["AMCLatinAmerica.us@SD"]


def test_write_languages_maps_the_first_iso_code(tmp_path, monkeypatch):
    monkeypatch.setattr(
        MODULE.yaml, "safe_dump",
        lambda data, handle, **kwargs: handle.write(
            "".join(f"{key}: {value}\n" for key, value in data.items())))
    MODULE.write_languages(str(tmp_path), [
        {"tvg_id": "Cinecanal.us@Panregional", "languages": ["spa", "eng"]},
        {"tvg_id": "NoLang.us@SD", "languages": []},
        {"tvg_id": "", "languages": ["eng"]},
    ])
    text = (tmp_path / "languages.yml").read_text(encoding="utf-8")
    assert 'Cinecanal.us@Panregional: spa' in text
    assert "NoLang" not in text


def test_language_overrides_beat_the_catalog(tmp_path, monkeypatch):
    monkeypatch.setattr(
        MODULE.yaml, "safe_dump",
        lambda data, handle, **kwargs: handle.write(
            "".join(f"{key}: {value}\n" for key, value in data.items())))
    overrides = MODULE.load_language_overrides(
        {"language_overrides": {"Cinecanal.us@Panregional": "ENG"}})
    assert overrides == {"Cinecanal.us@Panregional": "eng"}
    MODULE.write_languages(str(tmp_path), [
        {"tvg_id": "Cinecanal.us@Panregional", "languages": ["spa"]},
        {"tvg_id": "CinemaxLatinAmerica.us@SD", "languages": ["spa"]},
    ], overrides)
    text = (tmp_path / "languages.yml").read_text(encoding="utf-8")
    assert "Cinecanal.us@Panregional: eng" in text
    assert "CinemaxLatinAmerica.us@SD: spa" in text
    with __import__("pytest").raises(SystemExit):
        MODULE.load_language_overrides({"language_overrides": {"A.us@SD": "??"}})
