"""Guard the Servarr login probe's boolean rememberMe field.

Radarr 7 rejects a form-urlencoded empty string for ``rememberMe`` with HTTP
400, which makes the deploy think admin credentials are wrong on every run.
The probe must send a boolean value accepted by Radarr and Sonarr.
"""
from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_servarr_login_probe_uses_boolean_remember_me():
    text = (ROOT / "roles" / "helpers" / "tasks" / "ensure_servarr_auth.yml").read_text(
        encoding="utf-8"
    )
    assert "rememberMe: false" in text
    assert 'rememberMe: ""' not in text
