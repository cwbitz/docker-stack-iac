"""Coverage for the channel-name country precedence in ``iptv_names``."""
from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "iptv_names.py"


def _load():
    spec = importlib.util.spec_from_file_location("iptv_names", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def test_one_title_country_wins_over_a_contradicting_feed():
    assert MODULE.country(
        "PlutoTVCultFilms.de@GB", "Pluto TV Cult Films (Germany)") == "DE"


def test_a_multi_country_title_falls_through_to_the_feed():
    assert MODULE.country(
        "AXNBlack.us@Hungary", "AXN Black (United States) Hungary") == "HU"
    assert MODULE.country(
        "ComedyCentral.us@CA", "Comedy Central (United States) CA") == "CA"
    assert MODULE.country(
        "AuctionHunters.de@GB", "Auction Hunters (Germany) GB") == "UK"
    assert MODULE.country(
        "AXNBlack.us@CzechRepublic",
        "AXN Black (United States) Czech Republic") == "CZ"
    assert MODULE.country(
        "AXNWhite.us@CzechRepublic",
        "AXN White (United States) CzechRepublic") == "CZ"


def test_a_camel_cased_feed_names_its_country():
    assert MODULE.country("FOXCentral.mx@CostaRica", "FOX Central (1080p)") == "CR"
    assert MODULE.country(
        "TNTSportsPremium.cl@ArgentinaHD",
        "TNT Sports Premium ArgentinaHD (1080p)") == "AR"


def test_a_two_letter_feed_that_is_not_a_country_falls_through():
    assert MODULE.country("CuriosityNOW.de@EN", "Curiosity NOW EN") == "DE"
    assert MODULE.country("ABCTV.au@NT", "ABC TV NT (720p)") == "AU"
    assert MODULE.country("ABCTV.au@WA", "ABC TV WA (720p)") == "AU"
    assert MODULE.country("ABCTV.au@SA", "ABC TV SA (720p)") == "AU"


def test_country_spellings_the_catalog_uses_are_recognised():
    assert MODULE.country("AMCEurope.uk@Bulgary", "AMC Europe Bulgary") == "BG"
    assert MODULE.country("BBCEarth.uk@Czechia", "BBC Earth Czechia") == "CZ"
    assert MODULE.country("BBCEarth.uk@Turkiye", "BBC Earth Turkiye") == "TR"
    assert MODULE.country(
        "CanalPlusActionEurope.nl@Magyar",
        "Canal+ Action Europe Magyar") == "HU"
    assert MODULE.country(
        "BBCOne.uk@NorthernIreland",
        "BBC One Northern Ireland (720p) [Geo-blocked]") == "UK"


def test_a_trailing_title_code_counts_only_when_the_feed_repeats_it():
    assert MODULE.country("FUELTV.pt@AU", "FUEL TV AU (1080p)") == "AU"
    assert MODULE.country("DatingNakedUK.se@SE", "Dating Naked UK") == "SE"
    assert MODULE.country("FunnyAF.us@SD", "Funny AF") == "US"
    assert MODULE.country("PlutoTVSciFi.us@US", "Pluto TV Sci-Fi") == "US"
    assert MODULE.country("ZeeDilSe.in@HD", "Zee Dil Se (1080p)") == "IN"


def test_feed_country_wins_without_a_title_country():
    assert MODULE.country(
        "ThePetCollective.us@Australia", "The Pet Collective") == "AU"
    assert MODULE.country(
        "AELatinAmerica.us@Brazil", "A&E Latin America Brazil") == "BR"


def test_suffix_country_wins_without_a_title_or_named_feed():
    assert MODULE.country("TCM.us@East", "Turner Classic Movies") == "US"


def test_title_country_is_case_insensitive_and_ignores_the_old_prefix():
    assert MODULE.country(
        "CBCTelevision.ca@CBXTDT",
        "[CA] CBC Television CBXT-DT (720p) [Geo-blocked]") == "CA"
    assert MODULE.country(
        "SomeChannel.us@SD", "[US] Made in germany") == "DE"


def test_natural_key_sorts_numbered_series_numerically():
    names = ["[CN] CCTV-10", "[CN] CCTV-17", "[CN] CCTV-7", "[CN] CCTV-1"]
    assert sorted(names, key=MODULE.natural_key) == [
        "[CN] CCTV-1", "[CN] CCTV-7", "[CN] CCTV-10", "[CN] CCTV-17"]


def test_natural_key_keeps_punctuation_suffixes_after_the_number():
    names = ["[CN] CCTV-5+", "[CN] CCTV-5", "[CN] CCTV-4K", "[CN] CCTV-4"]
    assert sorted(names, key=MODULE.natural_key) == [
        "[CN] CCTV-4", "[CN] CCTV-4K", "[CN] CCTV-5", "[CN] CCTV-5+"]
