"""Coverage for the pure helpers in ``scripts/attach_backup_streams.py``."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
SCRIPT = ROOT / "scripts" / "attach_backup_streams.py"

sys.modules.setdefault("yaml", types.SimpleNamespace(safe_load=lambda *_: {}))


def _load():
    spec = importlib.util.spec_from_file_location("attach_backup_streams", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def test_manifest_entries_parse_each_entry(tmp_path):
    source = tmp_path / "in.m3u"
    source.write_text(
        '#EXTM3U\n'
        '#EXTINF:-1 tvg-id="a.us@SD",Alpha\n'
        "http://example.com/one.m3u8\n"
        '#EXTINF:-1 tvg-id="a.us@SD",Alpha\n'
        "http://example.com/two.m3u8\n",
        encoding="utf-8")
    assert list(MODULE.manifest_entries(source.read_text(encoding="utf-8"))) == [
        ("a.us@SD", "Alpha", "http://example.com/one.m3u8"),
        ("a.us@SD", "Alpha", "http://example.com/two.m3u8"),
    ]


def test_stream_ids_separate_the_slate():
    streams = {
        1: {"url": "http://example.com/a.m3u8", "name": "Alpha"},
        2: {"url": "http://127.0.0.1:9721/slate.ts?channel=x",
            "name": "Could Not Dispatch"},
        3: {"url": "http://127.0.0.1:9721/slate.ts?channel=x",
            "name": "Could Not Dispatch"},
    }
    regular, slate = MODULE.stream_ids({"streams": [1, 2, 3]}, streams)
    assert regular == [1]
    assert slate == [2]
