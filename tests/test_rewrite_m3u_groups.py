"""Coverage for ``scripts/rewrite_m3u_groups.py``; no network."""
from __future__ import annotations

import importlib.util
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


def _run(tmp_path, text, prefer="", extra=()):
    source = tmp_path / "in.m3u"
    out = tmp_path / "out.m3u"
    source.write_text(text, encoding="utf-8")
    MODULE.main(["--input", str(source), "--out", str(out),
                 "--prefer", prefer, *extra])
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


def test_sort_by_name_writes_sequential_provider_numbers(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="zulu.us@SD", group="News", name="Zulu")
            + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha"))
    out = _run(tmp_path, text, extra=["--sort-by-name"])
    assert out.index("Alpha") < out.index("Zulu")
    assert 'tvg-chno="1"' in _entry(out, "Alpha")
    assert 'tvg-chno="2"' in _entry(out, "Zulu")


def test_sort_uses_the_country_prefix(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="alpha.us@SD", group="News", name="Alpha")
            + ENTRY.format(tvg="zulu.ca@SD", group="News", name="Zulu"))
    out = _run(tmp_path, text, extra=["--sort-by-name"])
    assert out.index("Zulu") < out.index("Alpha")


def test_sort_by_name_orders_a_numbered_series_naturally(tmp_path):
    text = ("#EXTM3U\n"
            + ENTRY.format(tvg="CCTV10.cn@SD", group="News", name="[CN] CCTV-10")
            + ENTRY.format(tvg="CCTV17.cn@SD", group="News", name="[CN] CCTV-17")
            + ENTRY.format(tvg="CCTV7.cn@SD", group="News", name="[CN] CCTV-7"))
    out = _run(tmp_path, text, extra=["--sort-by-name"])
    assert out.index("CCTV-7") < out.index("CCTV-10") < out.index("CCTV-17")


def test_no_single_category_keeps_the_source_group(tmp_path):
    text = "#EXTM3U\n" + ENTRY.format(tvg="d.us@SD", group="Animation;Kids", name="D")
    out = _run(tmp_path, text, extra=["--no-single-category", "--sort-by-name"])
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
