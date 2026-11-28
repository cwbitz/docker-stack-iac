#!/usr/bin/env python
"""Apply the output-id patch, then hand over to the image entrypoint."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import apply_output_ids  # noqa: E402

if apply_output_ids.main() != 0:
    print("apply_output_ids: continuing with the upstream default", file=sys.stderr)

os.execv("/app/docker/entrypoint.sh", ["/app/docker/entrypoint.sh", *sys.argv[1:]])
