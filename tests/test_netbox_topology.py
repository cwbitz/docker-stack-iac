"""Coverage for the NetBox topology reconciler's pure helpers.

The module imports PyYAML lazily, so these tests run in the helper-suite
environment even when PyYAML is only installed in the Ansible virtualenv.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location(
        "netbox_topology", ROOT / "scripts" / "netbox_topology.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


MODULE = _load()


def minimal_topology(**overrides):
    data = {
        "sites": [{"name": "Example Home", "slug": "example-home"}],
        "manufacturers": [{"name": "Generic", "slug": "generic"}],
        "platforms": [{"name": "Debian", "slug": "debian"}],
        "device_roles": [{"name": "Router", "slug": "router"}],
        "device_types": [
            {"manufacturer": "generic", "model": "Generic Router", "slug": "generic-router"}
        ],
        "cluster_types": [{"name": "Proxmox VE", "slug": "proxmox-ve"}],
        "clusters": [{"name": "pve-1", "type": "proxmox-ve", "site": "example-home"}],
        "devices": [
            {
                "name": "router-1",
                "site": "example-home",
                "role": "router",
                "device_type": "generic-router",
                "platform": "debian",
                "interfaces": [{"name": "br-lan", "type": "bridge"}],
            }
        ],
        "vms": [],
        "vlans": [{"vid": 10, "name": "LAN", "site": "example-home"}],
        "prefixes": [{"prefix": "192.0.2.0/24", "site": "example-home", "vlan": 10}],
        "ip_addresses": [
            {"address": "192.0.2.1/24", "device": "router-1", "interface": "br-lan"}
        ],
        "services": [{"name": "SSH", "device": "router-1", "protocol": "tcp", "ports": [22]}],
    }
    data.update(overrides)
    return data


def test_slugify():
    assert MODULE.slugify("Example Home") == "example-home"
    assert MODULE.slugify("A/B  c") == "a-b-c"


def test_valid_topology_passes():
    MODULE.validate_topology(minimal_topology())


def test_unknown_top_level_key_is_rejected():
    with pytest.raises(MODULE.TopologyError, match="unknown top-level"):
        MODULE.validate_topology(minimal_topology(racks=[]))


def test_duplicate_site_slug_is_rejected():
    data = minimal_topology()
    data["sites"].append({"name": "Other", "slug": "example-home"})
    with pytest.raises(MODULE.TopologyError, match="duplicate"):
        MODULE.validate_topology(data)


def test_device_reference_must_be_declared():
    data = minimal_topology()
    data["devices"][0]["platform"] = "missing"
    with pytest.raises(MODULE.TopologyError, match="unknown platform"):
        MODULE.validate_topology(data)


def test_unassigned_ip_is_allowed():
    data = minimal_topology()
    data["ip_addresses"].append({"address": "192.0.2.50/24", "status": "planned"})
    MODULE.validate_topology(data)


def test_ip_requires_a_declared_interface():
    data = minimal_topology()
    data["ip_addresses"][0]["interface"] = "missing"
    with pytest.raises(MODULE.TopologyError, match="no declared interface"):
        MODULE.validate_topology(data)


def test_service_requires_one_parent():
    data = minimal_topology()
    data["services"][0]["vm"] = "router-1"
    with pytest.raises(MODULE.TopologyError, match="exactly one"):
        MODULE.validate_topology(data)


def test_diff_accepts_nested_relations_and_choice_values():
    current = {
        "site": {"id": 1, "name": "Example Home"},
        "status": {"value": "active", "label": "Active"},
        "description": "unchanged",
    }
    desired = {"site": 1, "status": "active", "description": "unchanged"}
    assert MODULE._diff(current, desired) == {}


def test_diff_reports_only_changed_fields():
    current = {"description": "old", "status": {"value": "active"}}
    desired = {"description": "new", "status": "active"}
    assert MODULE._diff(current, desired) == {"description": "new"}


def test_has_tag_accepts_name_or_slug():
    assert MODULE._has_tag({"tags": [{"name": "iac-managed"}]}, "iac-managed")
    assert MODULE._has_tag({"tags": [{"slug": "iac-managed"}]}, "iac-managed")
    assert not MODULE._has_tag({"tags": [{"name": "other"}]}, "iac-managed")
