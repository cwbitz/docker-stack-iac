#!/usr/bin/env python3
"""Verify that the pinned nvidia_gpu_exporter version publishes its ``-nvml`` image.

The exporter's NVML backend ships only as the ``-nvml`` flavour (Docker Hub has no
such tag; GHCR does). Renovate tracks the plain semver tag, so a release that
publishes the image without that flavour would only fail at pull time on the
host. This check turns that into a red CI run on the bump PR instead.

Standard library only. Exit 1 with an actionable message when the tag is absent
or the registry cannot be reached after retries.
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request

VARS = "roles/observability/vars/main.yml"
REGISTRY = "ghcr.io"
REPO = "utkuozdemir/nvidia_gpu_exporter"
ACCEPT = ", ".join(
    [
        "application/vnd.oci.image.index.v1+json",
        "application/vnd.docker.distribution.manifest.list.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
        "application/vnd.docker.distribution.manifest.v2+json",
    ]
)


def pinned_version() -> str:
    text = open(VARS, encoding="utf-8").read()
    match = re.search(r'^nvidia_gpu_exporter_version:\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        sys.exit(f"check_nvml_tag: nvidia_gpu_exporter_version not found in {VARS}")
    return match.group(1)


def token() -> str:
    url = f"https://{REGISTRY}/token?service={REGISTRY}&scope=repository:{REPO}:pull"
    with urllib.request.urlopen(url, timeout=15) as resp:
        return json.load(resp)["token"]


def tag_exists(tag: str, auth: str, attempts: int = 3) -> tuple[bool, str]:
    url = f"https://{REGISTRY}/v2/{REPO}/manifests/{tag}"
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {auth}", "Accept": ACCEPT})
    last = ""
    for attempt in range(1, attempts + 1):
        try:
            with urllib.request.urlopen(request, timeout=20) as resp:
                return resp.status == 200, f"HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return False, "HTTP 404 (tag not published)"
            last = f"HTTP {exc.code}"
        except Exception as exc:  # noqa: BLE001 - network errors of any kind are retried
            last = str(exc)
        time.sleep(2 * attempt)
    return False, last or "unreachable"


def main() -> int:
    version = pinned_version()
    tag = f"{version}-nvml"
    try:
        auth = token()
    except Exception as exc:  # noqa: BLE001
        print(f"check_nvml_tag: cannot reach {REGISTRY}: {exc}", file=sys.stderr)
        return 1
    ok, detail = tag_exists(tag, auth)
    if ok:
        print(f"check_nvml_tag: {REGISTRY}/{REPO}:{tag} exists")
        return 0
    print(
        f"check_nvml_tag: {REGISTRY}/{REPO}:{tag} is missing ({detail}).\n"
        f"  The pinned version {version} has no NVML flavour, so a deploy with\n"
        "  containers.observability.nvidia_gpu_exporter.backend=nvml cannot pull it.\n"
        "  Either bump to a version that publishes the -nvml tag, or set the backend\n"
        "  back to exec (nvidia-smi) until the flavour exists.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
