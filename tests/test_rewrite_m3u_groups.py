"""Coverage for ``scripts/rewrite_m3u_groups.py``; no network."""
from __future__ import annotations

import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rewrite_m3u_groups.py"


def _load():
    spec = importlib.util.spec_from_file_location("rewrite_m3u_groups", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()

ENTRY = '#EXTINF:-1 tvg-id="{tvg}" group-title="{group}",{name}\nhttp://example.com/{tvg}.m3u8\n'


def _entry(out, name):
    return next(line for line in out.splitlines()
                if line.startswith("#EXTINF") and line.endswith(name))


def _run(tmp_path, text, prefer="", extra=(), channel_map=None):
    source = tmp_path / "in.m3u"
    out = tmp_path / "out.m3u"
    source.write_text(text, encoding="utf-8")
    state = channel_map or tmp_path / "channel-numbers.json"
    MODULE.main(["--input", str(source), "--out", str(out),
                 "--channel-map", str(state), "--prefer", prefer, *extra])
    return out.read_text(encoding="utf-8")


def test_compound_groups_keep_the_first_category(tmp_path):
    text = "#EXTM3U\n" + ENTRY.format(tvg="a.us@SD", group="Animation;Kids;Religious", name="A")
    assert 'group-title="Animation"' in _run(tmp_path, text)


def test_a_single_group_is_left_untouched(tmp_path):
    text = "#EXTM3U\n" + ENTRY.format(tvg="b.us@SD", group="US", name="B")
    assert 'group-title="US"' in _run(tmp_path, text)


def test_prefer_picks_a_named_category(tmp_path):
    text = "#EXTM3U\n" + ENTRY.format(tvg="c.us@SD", group="General;News;Public", name="C")
    assert 'group-title="News"' in _run(tmp_path, text, prefer="Sports,News")


def test_input_order_is_preserved_and_numbers_are_assigned_once(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="zulu.us@SD", group="News", name="Zulu")
            + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha"))
    state = tmp_path / "channel-numbers.json"
    out = _run(tmp_path, text, channel_map=state)
    assert out.index("Zulu") < out.index("Alpha")
    assert 'tvg-chno="1"' in _entry(out, "Zulu")
    assert 'tvg-chno="2"' in _entry(out, "Alpha")
    assert json.loads(state.read_text(encoding="utf-8"))["channels"] == {
        "zulu.us@SD": 1,
        "alpha.us@SD": 2,
    }


def test_existing_channels_keep_numbers_when_a_new_channel_is_inserted(tmp_path):
    state = tmp_path / "channel-numbers.json"
    first = ("#EXTM3U\n"
             + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha")
             + ENTRY.format(tvg="zulu.us@SD", group="News", name="Zulu"))
    _run(tmp_path, first, channel_map=state)
    second = ("#EXTM3U\n"
              + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha")
              + ENTRY.format(tvg="middle.us@SD", group="News", name="Middle")
              + ENTRY.format(tvg="zulu.us@SD", group="News", name="Zulu"))
    out = _run(tmp_path, second, channel_map=state)
    assert 'tvg-chno="1"' in _entry(out, "Alpha")
    assert 'tvg-chno="3"' in _entry(out, "Middle")
    assert 'tvg-chno="2"' in _entry(out, "Zulu")


def test_removed_channel_keeps_its_number_for_a_later_re_add(tmp_path):
    state = tmp_path / "channel-numbers.json"
    both = ("#EXTM3U\n"
            + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha")
            + ENTRY.format(tvg="zulu.us@SD", group="News", name="Zulu"))
    _run(tmp_path, both, channel_map=state)
    only_alpha = "#EXTM3U\n" + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha")
    _run(tmp_path, only_alpha, channel_map=state)
    readded = ("#EXTM3U\n"
               + ENTRY.format(tvg="new.us@SD", group="News", name="New")
               + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha")
               + ENTRY.format(tvg="zulu.us@SD", group="News", name="Zulu"))
    out = _run(tmp_path, readded, channel_map=state)
    assert 'tvg-chno="3"' in _entry(out, "New")
    assert 'tvg-chno="1"' in _entry(out, "Alpha")
    assert 'tvg-chno="2"' in _entry(out, "Zulu")


def test_entries_sharing_a_tvg_id_share_a_number(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="same.us@SD", group="News", name="Feed 1")
            + ENTRY.format(tvg="same.sd@HD", group="News", name="Feed 2"))
    out = _run(tmp_path, text)
    assert 'tvg-chno="1"' in _entry(out, "Feed 1")
    assert 'tvg-chno="2"' in _entry(out, "Feed 2")
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="same.us@SD", group="News", name="Feed 1")
            + '#EXTINF:-1 tvg-id="same.us@SD" group-title="News",Feed 1 backup\n'
            + "http://example.com/same-backup.m3u8\n")
    out = _run(tmp_path, text, channel_map=tmp_path / "another.json")
    assert out.count('tvg-chno="1"') == 2


def test_no_single_category_keeps_the_source_group(tmp_path):
    text = "#EXTM3U\n" + ENTRY.format(tvg="d.us@SD", group="Animation;Kids", name="D")
    out = _run(tmp_path, text, extra=["--no-single-category"])
    assert 'group-title="Animation;Kids"' in out
    assert 'tvg-chno="1"' in out


def test_include_keeps_only_matching_display_names(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="MiamiTV.us@SD", group="XXX", name="Miami TV")
            + ENTRY.format(tvg="Other.us@SD", group="News", name="Other"))
    out = _run(tmp_path, text, extra=["--include", r"^Miami TV$"])
    assert "Miami TV" in out
    assert "Other" not in out


def test_non_group_lines_are_untouched(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="e.zz", group="Movies", name="E"))
    text = text.replace("http://example.com/e.zz.m3u8", "http://example.com/e;f.m3u8")
    assert "e;f.m3u8" in _run(tmp_path, text)
