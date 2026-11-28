#!/usr/bin/env python
"""Default the M3U/EPG output to the stable ``tvg_id``.

Dispatcharr's output endpoints default ``tvg_id_source`` to the mutable channel
number, so a client that refreshes its guide and playlist at different times
pairs a channel with another channel's programmes. This changes the default in
the pinned image; ``?tvg_id_source=channel_number`` remains an opt-out. A
changed upstream line is reported instead of silently running unpatched.
"""
from __future__ import annotations

import sys
from pathlib import Path

OUTPUT_FILES = (
    Path("/app/apps/output/views.py"),
    Path("/app/apps/output/epg.py"),
)
OLD_DEFAULT = "request.GET.get('tvg_id_source', 'channel_number').lower()"
NEW_DEFAULT = "request.GET.get('tvg_id_source', 'tvg_id').lower()"


def main() -> int:
    for path in OUTPUT_FILES:
        text = path.read_text(encoding="utf-8")
        if NEW_DEFAULT in text and OLD_DEFAULT not in text:
            continue
        if text.count(OLD_DEFAULT) != 1:
            print(
                f"apply_output_ids: expected one tvg_id_source default in {path}; "
                "the pinned image changed and the patch needs updating",
                file=sys.stderr,
            )
            return 1
        path.write_text(
            text.replace(OLD_DEFAULT, NEW_DEFAULT, 1), encoding="utf-8"
        )
        print(f"apply_output_ids: default tvg_id_source=tvg_id in {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
