"""Registry mirror routing for canonical image references."""
from __future__ import annotations

import importlib.util
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "registry_mirror", ROOT / "filter_plugins" / "registry_mirror.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(MODULE)
image_ref = MODULE.image_ref


def test_ghcr_mirror_replaces_the_upstream_host():
    assert image_ref("ghcr.io/goauthentik/server:2026.11.0", "ghcr.nju.edu.cn") == (
        "ghcr.nju.edu.cn/goauthentik/server:2026.11.0"
    )
    assert image_ref("ghcr.io/goauthentik/server:2026.11.0", "https://ghcr.nju.edu.cn/") == (
        "ghcr.nju.edu.cn/goauthentik/server:2026.11.0"
    )


def test_empty_ghcr_mirror_keeps_the_canonical_reference():
    assert image_ref("ghcr.io/goauthentik/server:2026.11.0", "") == (
        "ghcr.io/goauthentik/server:2026.11.0"
    )


def test_docker_hub_and_gitlab_routing():
    assert image_ref("docker.io/library/postgres:19.0", "ghcr.nju.edu.cn") == "library/postgres:19.0"
    assert image_ref("postgres:19.0", "ghcr.nju.edu.cn") == "postgres:19.0"
    assert image_ref(
        "registry.gitlab.com/group/app:1.0", "ghcr.nju.edu.cn", "glcr.example.net"
    ) == "glcr.example.net/group/app:1.0"
    assert image_ref("registry.gitlab.com/group/app:1.0") == "registry.gitlab.com/group/app:1.0"
