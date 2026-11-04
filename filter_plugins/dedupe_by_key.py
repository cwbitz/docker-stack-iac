"""Deduplicate a list of mappings by one key, keeping the last occurrence.

Used by the per-host configuration merge: a fragment that restates a base list
entry (Prometheus ``scrape_configs`` by ``job_name``, for example) replaces that
entry instead of leaving two of them, which the target rejects.
"""

from __future__ import annotations

from collections.abc import Mapping

try:
    from ansible.errors import AnsibleFilterError
except ModuleNotFoundError:  # the unit suite imports the plugin outside Ansible
    class AnsibleFilterError(Exception):
        """Fallback error type when the Ansible runtime is not importable."""


def dedupe_by_key(items, key):
    """Return ``items`` with only the last mapping per value of ``key``.

    Items that are not mappings, or that do not carry the key, are kept as they
    are: they cannot collide. The position of the surviving entry is the position
    of its last occurrence, so a replacement stays where the base declared it.
    """
    if not isinstance(items, (list, tuple)):
        raise AnsibleFilterError(
            "dedupe_by_key expects a list, got %s" % type(items).__name__
        )
    if not isinstance(key, str) or not key:
        raise AnsibleFilterError("dedupe_by_key expects a non-empty key name")

    last: dict = {}
    for index, item in enumerate(items):
        if isinstance(item, Mapping) and key in item:
            last[item[key]] = index

    kept = []
    for index, item in enumerate(items):
        if isinstance(item, Mapping) and key in item and last[item[key]] != index:
            continue
        kept.append(item)
    return kept


class FilterModule:
    def filters(self):
        return {"dedupe_by_key": dedupe_by_key}
