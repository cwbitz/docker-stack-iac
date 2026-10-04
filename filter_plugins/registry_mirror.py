"""Registry mirror resolution for container image references.

Exposes the ``image_ref`` filter, used by every compose template so a canonical
upstream image reference is rewritten to its mirror-routed form based on the
image's registry. The canonical reference always names the upstream registry
(docker.io/ghcr.io/registry.gitlab.com/...) so Renovate annotations and version
pins stay on the canonical source.

Mirror prefixes are operator-set (empty = pull directly):

* ``registry_mirror_ghcr``   - prepended to ``ghcr.io/...`` references
  (GHCR mirrors keep the full ``ghcr.io/...`` path after the proxy host).
* ``registry_mirror_gitlab`` - replaces the ``registry.gitlab.com`` host
  (mirror host + ``/`` + the repository path, e.g.
  ``glcr.nju.edu.cn/storyteller-platform/storyteller``).
* Docker Hub (bare names or ``docker.io/``) is returned unchanged: the daemon's
  ``registry-mirrors`` config already routes those pulls, and an image reference
  cannot carry a URL scheme.

Usage in a template: ``image: {{ 'ghcr.io/foo/bar:1.2.3' | image_ref }}``.
"""

from __future__ import annotations

# Prefer Ansible's own exception type so failures surface as filter errors; fall
# back to a plain ValueError when imported outside an Ansible runtime (editors,
# linters, direct execution), which keeps static tooling from reporting an
# unresolved import.
try:  # pragma: no cover - exercised by the Ansible runtime
    from ansible.errors import AnsibleFilterError as _FilterError
except ImportError:  # pragma: no cover - outside Ansible
    _FilterError = ValueError

GHCR_PREFIX = "ghcr.io/"
GITLAB_PREFIX = "registry.gitlab.com/"
DOCKERIO_PREFIX = "docker.io/"


def image_ref(image, ghcr_mirror="", gitlab_mirror=""):
    """Return ``image`` rewritten to its mirror-routed form.

    :param image: canonical image reference (e.g. ``ghcr.io/foo/bar:1.2``).
    :param ghcr_mirror: prefix for ``ghcr.io/...`` (empty = direct).
    :param gitlab_mirror: prefix for ``registry.gitlab.com/...`` (empty = direct).
    """
    if image is None or str(image) == "":
        raise _FilterError("image_ref requires a non-empty image reference")
    ref = str(image)
    if ref.startswith(DOCKERIO_PREFIX):
        ref = ref[len(DOCKERIO_PREFIX):]
    if ref.startswith(GHCR_PREFIX):
        return f"{ghcr_mirror or ''}{ref}"
    if ref.startswith(GITLAB_PREFIX):
        if gitlab_mirror:
            return f"{gitlab_mirror.rstrip('/')}/{ref[len(GITLAB_PREFIX):]}"
        return ref
    return ref


class FilterModule:
    """Ansible filter plugin entry point."""

    def filters(self):
        return {"image_ref": image_ref}
