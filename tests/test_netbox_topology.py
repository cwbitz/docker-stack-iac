"""Coverage for the NetBox topology reconciler's pure helpers.

The module imports PyYAML lazily, so these tests run in the helper-suite
environment even when PyYAML is only installed in the Ansible virtualenv.
"""
from __future__ import annotations

import importlib.util
import pathlib
import re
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


def test_device_location_must_be_declared_and_match_site():
    data = minimal_topology()
    data["locations"] = [{"name": "Main Room", "slug": "main-room", "site": "example-home"}]
    data["devices"][0]["location"] = "missing"
    with pytest.raises(MODULE.TopologyError, match="unknown location"):
        MODULE.validate_topology(data)
    data["devices"][0]["location"] = "main-room"
    MODULE.validate_topology(data)
    data["sites"].append({"name": "Branch", "slug": "branch"})
    data["locations"].append({"name": "Branch Room", "slug": "branch-room", "site": "branch"})
    data["devices"][0]["location"] = "branch-room"
    with pytest.raises(MODULE.TopologyError, match="not in site"):
        MODULE.validate_topology(data)


def test_device_cluster_must_be_declared():
    data = minimal_topology()
    data["devices"][0]["cluster"] = "missing"
    with pytest.raises(MODULE.TopologyError, match="unknown cluster"):
        MODULE.validate_topology(data)
    data["devices"][0]["cluster"] = "pve-1"
    MODULE.validate_topology(data)


def test_unassigned_ip_is_allowed():
    data = minimal_topology()
    data["ip_addresses"].append({"address": "192.0.2.50/24", "status": "reserved"})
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


def test_invalid_status_is_rejected_before_any_api_call():
    data = minimal_topology()
    data["ip_addresses"] = [{"address": "192.0.2.50/24", "status": "planned"}]
    with pytest.raises(MODULE.TopologyError, match="invalid status 'planned'"):
        MODULE.validate_topology(data)


def test_valid_status_choices_are_accepted():
    data = minimal_topology()
    data["sites"][0]["status"] = "planned"
    data["ip_addresses"][0]["status"] = "reserved"
    data["vlans"][0]["status"] = "reserved"
    data["prefixes"][0]["status"] = "container"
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


def test_prune_endpoints_are_unique_and_canonical():
    endpoints = [endpoint for endpoint, _ in MODULE.KINDS]
    assert len(endpoints) == len(set(endpoints))
    assert "/api/virtualization/cluster-types/" in endpoints
    assert "/api/dcim/cables/" in endpoints
    assert "/api/wireless/wireless-lans/" in endpoints
    for endpoint in endpoints:
        assert endpoint.startswith("/api/") and endpoint.endswith("/")


def test_interface_membership_wireless_and_mac_are_reconciled():
    data = minimal_topology(
        wireless_lans=[
            {"ssid": "Example", "site": "example-home", "vlan": 10, "auth_type": "wpa-personal"}
        ],
    )
    data["devices"][0]["interfaces"] = [
        {
            "name": "br-lan",
            "type": "bridge",
            "mode": "tagged",
            "untagged_vlan": 10,
            "tagged_vlans": [],
            "wireless_lans": ["Example"],
        },
        {
            "name": "eth0",
            "type": "1000base-t",
            "bridge": "br-lan",
            "mac_address": "aa:bb:cc:dd:ee:ff",
        },
    ]
    reconciler = _reconcile(data)
    posts = reconciler.api.posts
    br_lan = next(
        body for endpoint, body in posts
        if endpoint == "/api/dcim/interfaces/" and body["name"] == "br-lan"
    )
    assert br_lan["mode"] == "tagged"
    assert isinstance(br_lan["untagged_vlan"], int)
    assert br_lan["wireless_lans"]
    patches = [body for _path, body in reconciler.api.patches]
    assert any("bridge" in body for body in patches)
    assert any("primary_mac_address" in body for body in patches)
    mac = next(body for endpoint, body in posts if endpoint == "/api/dcim/mac-addresses/")
    assert mac["mac_address"] == "AA:BB:CC:DD:EE:FF"


def test_cable_payload_uses_interface_terminations():
    data = minimal_topology(
        devices=[
            {
                "name": "router-1",
                "site": "example-home",
                "role": "router",
                "device_type": "generic-router",
                "interfaces": [{"name": "eth0"}],
            },
            {
                "name": "switch-1",
                "site": "example-home",
                "role": "router",
                "device_type": "generic-router",
                "interfaces": [{"name": "port1"}],
            },
        ],
        ip_addresses=[],
        cables=[
            {
                "label": "router-1:eth0--switch-1:port1",
                "a": {"device": "router-1", "interface": "eth0"},
                "b": {"device": "switch-1", "interface": "port1"},
                "type": "cat6",
                "status": "connected",
            }
        ],
    )
    reconciler = _reconcile(data)
    cable = next(
        body for endpoint, body in reconciler.api.posts if endpoint == "/api/dcim/cables/"
    )
    assert cable["label"] == "router-1:eth0--switch-1:port1"
    assert cable["type"] == "cat6"
    assert cable["a_terminations"][0]["object_type"] == "dcim.interface"
    assert cable["b_terminations"][0]["object_type"] == "dcim.interface"


def test_cable_requires_declared_device_interfaces():
    data = minimal_topology(
        cables=[
            {
                "label": "bad-cable",
                "a": {"device": "router-1", "interface": "missing"},
                "b": {"device": "router-1", "interface": "br-lan"},
            }
        ]
    )
    with pytest.raises(MODULE.TopologyError, match="undeclared device interface"):
        MODULE.validate_topology(data)


def test_cable_label_is_unique():
    cable = {
        "label": "duplicate",
        "a": {"device": "router-1", "interface": "br-lan"},
        "b": {"device": "router-1", "interface": "br-lan"},
    }
    data = minimal_topology(cables=[cable, dict(cable)])
    with pytest.raises(MODULE.TopologyError, match="duplicate"):
        MODULE.validate_topology(data)


def test_wireless_lan_requires_a_declared_vlan():
    data = minimal_topology(
        wireless_lans=[{"ssid": "Example", "site": "example-home", "vlan": 99}]
    )
    with pytest.raises(MODULE.TopologyError, match="unknown VLAN 99"):
        MODULE.validate_topology(data)


def test_interface_wireless_lan_must_be_declared():
    data = minimal_topology()
    data["devices"][0]["interfaces"][0]["wireless_lans"] = ["missing"]
    with pytest.raises(MODULE.TopologyError, match="unknown wireless LAN"):
        MODULE.validate_topology(data)


def test_interface_mode_and_mac_are_validated():
    data = minimal_topology()
    data["devices"][0]["interfaces"][0]["mode"] = "trunk"
    with pytest.raises(MODULE.TopologyError, match="invalid mode"):
        MODULE.validate_topology(data)
    data = minimal_topology()
    data["devices"][0]["interfaces"][0]["mac_address"] = "not-a-mac"
    with pytest.raises(MODULE.TopologyError, match="invalid MAC address"):
        MODULE.validate_topology(data)


def test_task_flags_exist_in_the_reconciler_cli():
    task_text = (ROOT / "roles/dev/tasks/netbox_topology.yml").read_text(encoding="utf-8")
    used = set(re.findall(r"(--[a-z][a-z-]*)", task_text))
    script_text = (ROOT / "scripts/netbox_topology.py").read_text(encoding="utf-8")
    known = set(re.findall(r'add_argument\("(--[a-z][a-z-]*)"', script_text))
    assert used, "the reconciler task passes no flags"
    assert used <= known, f"unknown reconciler flags: {sorted(used - known)}"


class FakeApi:
    """Records writes and returns the payload as the created object."""

    def __init__(self):
        self.posts = []
        self.patches = []
        self.next_id = 0

    def get_list(self, endpoint, query=None):
        return []

    def post(self, endpoint, body):
        self.next_id += 1
        self.posts.append((endpoint, body))
        return {"id": self.next_id, **body}

    def patch(self, path, body):
        self.patches.append((path, body))
        return {}

    def delete(self, path):
        return None


def _reconcile(topology):
    reconciler = MODULE.Reconciler("https://netbox.example", "nbt_key.token", 5.0, False, False)
    reconciler.api = FakeApi()
    reconciler.ensure_tag()
    reconciler.reconcile(topology)
    return reconciler


def test_location_and_device_cluster_payloads_match_the_netbox_api():
    data = minimal_topology()
    data["locations"] = [{"name": "Main Room", "slug": "main-room", "site": "example-home"}]
    data["devices"][0]["location"] = "main-room"
    data["devices"][0]["cluster"] = "pve-1"
    reconciler = _reconcile(data)
    posts = reconciler.api.posts
    location = next(body for endpoint, body in posts if endpoint == "/api/dcim/locations/")
    assert isinstance(location["site"], int)
    device = next(body for endpoint, body in posts if endpoint == "/api/dcim/devices/")
    assert isinstance(device["location"], int)
    assert isinstance(device["cluster"], int)


def test_untagged_vlan_can_be_cleared_when_mode_changes():
    data = minimal_topology(
        vlans=[{"vid": 10, "name": "LAN", "site": "example-home"}, {"vid": 999, "name": "PARKING", "site": "example-home"}],
    )
    data["devices"][0]["interfaces"] = [
        {"name": "port1", "type": "1000base-t", "mode": "tagged", "untagged_vlan": None, "tagged_vlans": [10]}
    ]
    data["ip_addresses"] = []
    reconciler = _reconcile(data)
    iface = next(
        body for endpoint, body in reconciler.api.posts if endpoint == "/api/dcim/interfaces/"
    )
    assert iface["mode"] == "tagged"
    assert iface["untagged_vlan"] is None
    assert len(iface["tagged_vlans"]) == 1


def test_service_payload_uses_the_parent_object_fields():
    reconciler = _reconcile(minimal_topology())
    payloads = [body for endpoint, body in reconciler.api.posts if endpoint == "/api/ipam/services/"]
    assert payloads
    payload = payloads[0]
    assert payload["parent_object_type"] == "dcim.device"
    assert isinstance(payload["parent_object_id"], int)
    assert "device" not in payload and "virtual_machine" not in payload


def test_vm_interface_type_is_rejected():
    data = minimal_topology()
    data["vms"] = [
        {"name": "vm-1", "cluster": "pve-1", "interfaces": [{"name": "eth0", "type": "virtio"}]}
    ]
    with pytest.raises(MODULE.TopologyError, match="carry no 'type'"):
        MODULE.validate_topology(data)


def test_prefix_and_vm_interface_payloads_match_the_netbox_api():
    data = minimal_topology()
    data["vms"] = [{"name": "vm-1", "cluster": "pve-1", "interfaces": [{"name": "eth0"}]}]
    reconciler = _reconcile(data)
    posts = reconciler.api.posts
    prefix = next(body for endpoint, body in posts if endpoint == "/api/ipam/prefixes/")
    assert prefix["scope_type"] == "dcim.site"
    assert isinstance(prefix["scope_id"], int)
    assert "site" not in prefix
    vm_interface = next(
        body for endpoint, body in posts if endpoint == "/api/virtualization/interfaces/"
    )
    assert vm_interface["name"] == "eth0"
    assert "type" not in vm_interface


class _QueryRecordingApi(FakeApi):
    """FakeApi that records every read query the reconciler sends."""

    def __init__(self):
        super().__init__()
        self.queries = []

    def get_list(self, endpoint, query=None):
        self.queries.append((endpoint, dict(query or {})))
        return []


def test_check_mode_never_filters_by_a_synthetic_parent_id():
    reconciler = MODULE.Reconciler("https://netbox.example", "nbt_key.token", 5.0, True, False)
    reconciler.api = _QueryRecordingApi()
    reconciler.ensure_tag()
    reconciler.reconcile(minimal_topology())
    assert reconciler.actions
    assert all(
        not any(isinstance(value, int) and value <= 0 for value in query.values())
        for _, query in reconciler.api.queries
    )
