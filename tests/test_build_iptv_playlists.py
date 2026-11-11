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


def test_channel_label_appends_the_country_code():
    assert MODULE.channel_label(channel(), index()) == "Example (US)"
    assert MODULE.channel_label(channel(country_code=None), index()) == "Example (XX)"


def test_upstream_country_name_in_the_channel_name_is_preserved():
    ch = channel(name="MTV (Germany)", country="Germany", country_code="DE")
    assert MODULE.channel_label(ch, index()) == "MTV (Germany) (DE)"


def test_a_country_named_at_the_end_of_the_channel_wins():
    ch = channel(name="NTD TV Canada", tvg_id="NTDTVCanada.us@East")
    countries = index()
    assert countries.code(ch) == "CA"
    assert MODULE.channel_label(ch, countries) == "NTD TV Canada (CA)"


def test_a_country_named_at_the_start_of_the_channel_wins():
    ch = channel(name="Afghanistan International", country="United Kingdom", country_code="UK")
    assert MODULE.channel_label(ch, index()) == "Afghanistan International (AF)"


def test_a_country_inside_the_name_is_not_used():
    ch = channel(name="30A Georgia Hollywood Review")
    assert MODULE.channel_label(ch, index()) == "30A Georgia Hollywood Review (US)"


def test_a_named_feed_wins_when_the_name_has_no_country():
    ch = channel(name="Example", tvg_id="Example.ru@US", country="Russia", country_code="RU")
    countries = index()
    assert countries.code(ch) == "US"
    assert MODULE.channel_label(ch, countries) == "Example (US)"


def test_a_two_letter_feed_code_is_used_when_it_is_a_known_country():
    ch = channel(name="Example", tvg_id="Example.ru@US", country="Russia", country_code="RU")
    assert MODULE.channel_label(ch, index(channel())) == "Example (US)"


def test_a_quality_feed_does_not_identify_a_country():
    ch = channel(name="Hero", tvg_id="Hero.fi@SD", country="Finland", country_code="FI")
    assert MODULE.channel_label(ch, index()) == "Hero (FI)"


def test_unknown_feed_falls_back_to_the_channel_country():
    ch = channel(name="Example", tvg_id="Example.us@East")
    assert MODULE.channel_label(ch, index()) == "Example (US)"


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


def test_lineups_skip_excluded_categories():
    catalog = [
        channel(name="A", group="Movies"),
        channel(name="B", group="Shop"),
        channel(name="C", group="News", country_code="IN", country="India"),
    ]
    base, lineups = lineups_for(
        catalog, {"lineup_countries": NAMED, "exclude_categories": ["Interactive", "Shop"]})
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
    _, lineups = lineups_for(catalog, {"lineup_countries": NAMED + ["RU"]})
    profiles = [entry[0] for entry in lineups]
    assert profiles == ["US", "US.General", "US.Animation"]
    assert lineups[2][2][0]["name"] == "Example"


def test_country_then_country_category_lineups_are_written():
    catalog = [
        channel(name="A", group="Movies", country_code="US"),
        channel(name="B", group="Movies", country_code="FR"),
        channel(name="C", group="Movies", country_code="UK"),
    ]
    _, lineups = lineups_for(catalog, {"lineup_countries": NAMED})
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
    _, lineups = lineups_for(catalog, {"lineup_countries": "all"})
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
        catalog, {"lineup_countries": "all", "lineup_category_countries": ["US"]})
    assert [entry[0] for entry in lineups] == ["FR", "US", "US.News"]


def test_language_lineups_follow_the_catalog_codes():
    catalog = [
        channel(name="A", languages=["eng"]),
        channel(name="B", languages=["eng", "fra"]),
        channel(name="C", language="Dari (Parsi)"),
    ]
    _, lineups = lineups_for(catalog, {"lineup_countries": [], "lineup_languages": "all"})
    assert [entry[0] for entry in lineups] == ["lang-dari-parsi", "lang-eng", "lang-fra"]
    assert [entry[1] for entry in lineups] == [
        "playlist-lang-dari-parsi.yml", "playlist-lang-eng.yml", "playlist-lang-fra.yml"]
    english = [entry for entry in lineups if entry[0] == "lang-eng"][0]
    assert sorted(c["name"] for c in english[2]) == ["A", "B"]


def test_a_language_list_limits_the_lineups():
    catalog = [
        channel(name="A", languages=["eng"]),
        channel(name="B", languages=["fra"]),
    ]
    _, lineups = lineups_for(
        catalog, {"lineup_countries": [], "lineup_languages": ["FRA"]})
    assert [entry[0] for entry in lineups] == ["lang-fra"]


def test_the_min_channel_threshold_skips_small_lineups():
    catalog = [
        channel(name="A", country_code="US", country="United States"),
        channel(name="B", country_code="FR", country="France"),
        channel(name="C", country_code="FR", country="France"),
    ]
    _, lineups = lineups_for(
        catalog, {"lineup_countries": "all", "lineup_min_channels": 2})
    assert [entry[0] for entry in lineups] == ["FR"]


def test_natural_key_sorts_digit_runs_numerically():
    names = ["CCTV 1", "CCTV 12", "CCTV 16", "CCTV 4", "CCTV 4K", "CCTV 5+", "CCTV 2"]
    assert sorted(names, key=MODULE.natural_key) == [
        "CCTV 1", "CCTV 2", "CCTV 4", "CCTV 4K", "CCTV 5+", "CCTV 12", "CCTV 16"]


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


def test_honk_groups_are_read_from_the_entry_and_its_includes(tmp_path):
    entry = tmp_path / "config.dae"
    entry.write_text(
        "include {\n    config.d/*.dae\n}\n\n"
        "group {\n"
        "    UK {\n        filter: name(regex: 'UK')\n    }\n"
        "    HK { filter: name(regex: 'HK') }\n"
        "}\n",
        encoding="utf-8",
    )
    fragments = tmp_path / "config.d"
    fragments.mkdir()
    (fragments / "10-routing.dae").write_text(
        "group {\n    US {\n        filter: group('UK')\n    }\n}\n",
        encoding="utf-8",
    )
    assert MODULE.honk_groups_from_config(entry) == {"UK", "HK", "US"}


def test_a_comment_is_not_mistaken_for_a_group(tmp_path):
    entry = tmp_path / "config.dae"
    entry.write_text(
        "group {\n    # DE {\n    UK {\n        filter: name('UK')\n    }\n}\n",
        encoding="utf-8",
    )
    assert MODULE.honk_groups_from_config(entry) == {"UK"}


def test_honk_routing_keeps_shared_hosts_and_unknown_countries_off_the_rules():
    catalog = [
        channel(name="A", url="https://uk-only.example/live.m3u8",
                country="United Kingdom", country_code="UK"),
        channel(name="B", url="https://shared.example/one.m3u8",
                country="United Kingdom", country_code="UK"),
        channel(name="C", url="https://shared.example/two.m3u8",
                country="United States", country_code="US"),
        channel(name="D", url="http://203.0.113.9/live.m3u8",
                country="United Kingdom", country_code="UK"),
        channel(name="E", url="https://ar-only.example/live.m3u8",
                country="Argentina", country_code="AR"),
    ]
    countries = MODULE.CountryIndex(catalog)
    domains, ips, shared = MODULE.build_honk_routing(catalog, countries, {"UK", "US"}, {})
    assert domains["UK"] == {"uk-only.example"}
    assert domains["US"] == set()
    assert ips["UK"] == {"203.0.113.9"}
    assert set(shared) == {"shared.example"}


def test_honk_routing_override_moves_a_shared_host():
    catalog = [
        channel(name="A", url="https://shared.example/one.m3u8",
                country="United Kingdom", country_code="UK"),
        channel(name="B", url="https://shared.example/two.m3u8",
                country="United States", country_code="US"),
    ]
    countries = MODULE.CountryIndex(catalog)
    domains, _, shared = MODULE.build_honk_routing(
        catalog, countries, {"UK", "US"}, {"shared.example": "UK"})
    assert domains["UK"] == {"shared.example"}
    assert shared == {}


def test_honk_routing_writes_one_rule_per_group(tmp_path):
    path = tmp_path / "honk-routing.dae"
    MODULE.write_honk_routing(path, {"UK": {"b.example", "a.example"}},
                              {"UK": {"2001:db8::1", "203.0.113.1"}})
    text = path.read_text(encoding="utf-8")
    assert 'full: "a.example"' in text
    assert 'full: "b.example"' in text
    assert ") -> UK" in text
    assert '        "2001:db8::1"' in text
    assert "        203.0.113.1" in text
    assert text.count("routing {") == 1


def test_honk_routing_omits_an_empty_routing_block(tmp_path):
    path = tmp_path / "honk-routing.dae"
    MODULE.write_honk_routing(path, {}, {})
    text = path.read_text(encoding="utf-8")
    assert "routing {" not in text
    assert MODULE.GENERATED_MARKER in text


@pytest.mark.parametrize("body", [
    "routing {\n    fallback: HK\n}\n",
    "routing {\n    dip(geoip:cn) -> direct(must)\n}\n",
    "dns {\n    routing {\n        request {\n            fallback: alidns\n        }\n    }\n}\n",
    "group {\n    UK {\n        filter: name('UK')\n    }\n}\n",
])
def test_honk_fragment_validator_rejects_non_rule_content(body):
    with pytest.raises(SystemExit):
        MODULE.validate_honk_fragment(body)


def test_honk_fragment_validator_accepts_generated_output(tmp_path):
    path = tmp_path / "honk-routing.dae"
    MODULE.write_honk_routing(path, {"UK": {"a.example"}}, {"US": {"203.0.113.1"}})
    MODULE.validate_honk_fragment(path.read_text(encoding="utf-8"))
