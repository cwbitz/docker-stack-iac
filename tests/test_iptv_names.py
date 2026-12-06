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
