"""The XMLTV duplicate-programme filter."""
from __future__ import annotations

import importlib.util
import pathlib

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "dedupe_xmltv.py"


def load_module():
    spec = importlib.util.spec_from_file_location("dedupe_xmltv", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module()

GUIDE = """\
<?xml version="1.0" encoding="UTF-8" ?><tv date="20260101">
<channel id="A.us@SD"><display-name>A</display-name></channel>
<programme start="1 +0000" stop="2 +0000" channel="A.us@SD"><title>One</title></programme>
<programme start="1 +0000" stop="2 +0000" channel="A.us@SD"><title>One</title></programme>
<programme start="2 +0000" stop="3 +0000" channel="A.us@SD"><title>Two</title></programme>
<programme start="2 +0000" stop="3 +0000" channel="B.us@SD"><title>Two</title></programme>
</tv>
"""


def test_dedupe_keeps_the_first_programme_and_other_channels(tmp_path):
    path = tmp_path / "guide.xml"
    path.write_text(GUIDE, encoding="utf-8")
    assert MODULE.dedupe(str(path)) == 1
    text = path.read_text(encoding="utf-8")
    assert text.count("<title>One</title>") == 1
    assert text.count("<title>Two</title>") == 2
    assert text.endswith("</tv>\n")


def test_dedupe_leaves_a_complete_guide_without_duplicates_alone(tmp_path):
    path = tmp_path / "guide.xml"
    path.write_text(GUIDE.replace(
        '<programme start="1 +0000" stop="2 +0000" channel="A.us@SD"><title>One</title></programme>\n',
        "", 1), encoding="utf-8")
    before = path.stat().st_mtime_ns
    assert MODULE.dedupe(str(path)) == 0
    assert path.stat().st_mtime_ns == before


def test_dedupe_skips_an_incomplete_guide(tmp_path):
    path = tmp_path / "guide.xml"
    path.write_text(GUIDE.rsplit("</tv>", 1)[0], encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    assert MODULE.dedupe(str(path)) == 0
    assert path.read_text(encoding="utf-8") == before
