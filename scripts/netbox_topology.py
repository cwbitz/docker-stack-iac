#!/usr/bin/env python3
"""Reconcile the NetBox topology declared in a per-host YAML file.

The operator-owned file lives at
``inventory/host_vars/<host>/.config/netbox/topology.yml`` (or the rendered
``topology.yml.j2`` variant). NetBox has no native declarative import, so this
helper performs the REST reconciliation:

* create missing objects, update changed fields and add the ``iac-managed`` tag;
* declare interface 802.1Q membership, MAC addresses, wireless LANs and cables;
* delete ``iac-managed`` objects that are no longer declared (``--prune``);
* ``--check`` reads only and prints the planned actions.

Only the standard library and PyYAML (already required by Ansible) are used.

Usage:
    netbox_topology.py --base-url https://netbox.example \
        --file inventory/host_vars/<host>/.config/netbox/topology.yml \
        --token-file /run/secrets/netbox-token --check

The token can also come from the environment (``--token-env``, default
``NETBOX_API_TOKEN``).
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    import yaml
except ModuleNotFoundError:  # pragma: no cover - Ansible always provides PyYAML
    yaml = None

TAG = "iac-managed"
TAG_COLOR = "607d8b"

ALLOWED_TOP_LEVEL = {
    "sites",
    "locations",
    "manufacturers",
    "platforms",
    "device_roles",
    "device_types",
    "cluster_types",
    "clusters",
    "vlans",
    "wireless_lans",
    "devices",
    "vms",
    "prefixes",
    "ip_addresses",
    "cables",
    "services",
}

STATUSES = {
    "sites": {"planned", "staging", "active", "decommissioning", "retired"},
    "locations": {"planned", "staging", "active", "decommissioning", "retired"},
    "clusters": {"planned", "staging", "active", "decommissioning", "offline"},
    "devices": {
        "offline",
        "active",
        "planned",
        "staged",
        "failed",
        "inventory",
        "decommissioning",
    },
    "vms": {
        "offline",
        "active",
        "planned",
        "staged",
        "failed",
        "decommissioning",
        "paused",
    },
    "vlans": {"active", "reserved", "deprecated"},
    "prefixes": {"container", "active", "reserved", "deprecated"},
    "ip_addresses": {"active", "reserved", "deprecated", "dhcp", "slaac"},
    "wireless_lans": {"active", "reserved", "disabled", "deprecated"},
}

INTERFACE_MODES = {"access", "tagged", "tagged-all", "q-in-q"}
INTERFACE_DUPLEX = {"half", "full", "auto"}
CABLE_TYPES = {
    "cat3",
    "cat5",
    "cat5e",
    "cat6",
    "cat6a",
    "cat7",
    "cat7a",
    "cat8",
    "mrj21-trunk",
    "dac-active",
    "dac-passive",
    "coaxial",
    "rg-6",
    "rg-8",
    "rg-11",
    "rg-59",
    "rg-62",
    "rg-213",
    "lmr-100",
    "lmr-200",
    "lmr-400",
    "mmf",
    "mmf-om1",
    "mmf-om2",
    "mmf-om3",
    "mmf-om4",
    "mmf-om5",
    "smf",
    "smf-os1",
    "smf-os2",
    "aoc",
    "power",
    "usb",
}
LINK_STATUSES = {"connected", "planned", "decommissioning"}
WIRELESS_AUTH_TYPES = {"open", "wep", "wpa-personal", "wpa-enterprise"}
WIRELESS_AUTH_CIPHERS = {"auto", "tkip", "aes"}
MAC_PATTERN = re.compile(r"^[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}$")


class TopologyError(Exception):
    """A topology file or NetBox response cannot be applied safely."""


class ApiError(TopologyError):
    """A NetBox API call failed."""


def slugify(value: str) -> str:
    """Return a NetBox-compatible slug for a short name."""
    cleaned = []
    previous_dash = False
    for char in str(value).strip().lower():
        if char.isascii() and char.isalnum():
            cleaned.append(char)
            previous_dash = False
        elif not previous_dash:
            cleaned.append("-")
            previous_dash = True
    slug = "".join(cleaned).strip("-")
    if not slug:
        raise TopologyError(f"cannot derive a slug from {value!r}")
    return slug


def _as_list(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    value = data.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise TopologyError(f"'{key}' must be a list")
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise TopologyError(f"'{key}[{index}]' must be a mapping")
    return value


def _require(item: dict[str, Any], key: str, where: str) -> Any:
    value = item.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        raise TopologyError(f"{where}: missing required '{key}'")
    return value


def _name(item: dict[str, Any], where: str) -> str:
    return str(_require(item, "name", where)).strip()


def _as_int(value: Any, where: str, field: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise TopologyError(f"{where}: '{field}' must be an integer") from exc


def _slug(item: dict[str, Any], where: str) -> str:
    value = item.get("slug")
    return str(value).strip() if value else slugify(_name(item, where))


def _check_status(item: dict[str, Any], where: str, kind: str) -> None:
    status = item.get("status")
    if status is None:
        return
    allowed = STATUSES[kind]
    if str(status) not in allowed:
        raise TopologyError(
            f"{where}: invalid status {status!r} (allowed: {', '.join(sorted(allowed))})"
        )


def _unique(items: list[dict[str, Any]], keyfn, where: str) -> None:
    seen: dict[Any, int] = {}
    for index, item in enumerate(items):
        key = keyfn(item, f"{where}[{index}]")
        if key in seen:
            raise TopologyError(f"{where}: duplicate key {key!r} at indexes {seen[key]} and {index}")
        seen[key] = index


def _validate_interface(
    iface: dict[str, Any],
    where: str,
    declared: set[str],
    vlan_vids: set[int],
    vlan_keys: set[tuple[str, int]],
    site: str | None,
    wireless_ssids: set[str],
    kind: str,
) -> str:
    name = str(_require(iface, "name", where))
    if kind == "vm" and "type" in iface:
        raise TopologyError(
            f"{where}: VM interfaces carry no 'type' in NetBox 4.7"
        )
    if iface.get("type") is not None and not isinstance(iface["type"], str):
        raise TopologyError(f"{where}: 'type' must be a string")
    if iface.get("mtu") is not None:
        mtu = _as_int(iface["mtu"], where, "mtu")
        if mtu < 68:
            raise TopologyError(f"{where}: 'mtu' must be at least 68")
    if iface.get("speed") is not None and _as_int(iface["speed"], where, "speed") < 0:
        raise TopologyError(f"{where}: 'speed' must not be negative")
    if iface.get("duplex") is not None and str(iface["duplex"]) not in INTERFACE_DUPLEX:
        raise TopologyError(
            f"{where}: invalid duplex {iface['duplex']!r} "
            f"(allowed: {', '.join(sorted(INTERFACE_DUPLEX))})"
        )
    mode = iface.get("mode")
    if mode is not None and str(mode) not in INTERFACE_MODES:
        raise TopologyError(
            f"{where}: invalid mode {mode!r} "
            f"(allowed: {', '.join(sorted(INTERFACE_MODES))})"
        )
    if iface.get("untagged_vlan") is not None:
        vid = _as_int(iface["untagged_vlan"], where, "untagged_vlan")
        if vid not in vlan_vids:
            raise TopologyError(f"{where}: unknown untagged VLAN {vid}")
        if site and (site, vid) not in vlan_keys:
            raise TopologyError(f"{where}: VLAN {vid} is not declared on site {site!r}")
    tagged = iface.get("tagged_vlans", [])
    if not isinstance(tagged, list):
        raise TopologyError(f"{where}: 'tagged_vlans' must be a list")
    for vid in tagged:
        vlan = _as_int(vid, where, "tagged_vlans")
        if vlan not in vlan_vids:
            raise TopologyError(f"{where}: unknown tagged VLAN {vlan}")
        if site and (site, vlan) not in vlan_keys:
            raise TopologyError(f"{where}: VLAN {vlan} is not declared on site {site!r}")
    for key in ("parent", "bridge"):
        if iface.get(key):
            reference = str(iface[key])
            if reference == name:
                raise TopologyError(f"{where}: '{key}' cannot reference itself")
            if reference not in declared:
                raise TopologyError(f"{where}: '{key}' references undeclared interface {reference!r}")
    if iface.get("mac_address") and not MAC_PATTERN.fullmatch(str(iface["mac_address"]).upper()):
        raise TopologyError(f"{where}: invalid MAC address {iface['mac_address']!r}")
    wlans = iface.get("wireless_lans", [])
    if not isinstance(wlans, list):
        raise TopologyError(f"{where}: 'wireless_lans' must be a list")
    for ssid in wlans:
        if str(ssid) not in wireless_ssids:
            raise TopologyError(f"{where}: unknown wireless LAN {ssid!r}")
    return name


def validate_topology(data: Any) -> None:
    """Validate the declared topology before any API call is made."""
    if not isinstance(data, dict):
        raise TopologyError("topology must be a mapping")
    unknown = set(data) - ALLOWED_TOP_LEVEL
    if unknown:
        raise TopologyError(f"unknown top-level keys: {', '.join(sorted(unknown))}")

    sites = _as_list(data, "sites")
    locations = _as_list(data, "locations")
    manufacturers = _as_list(data, "manufacturers")
    platforms = _as_list(data, "platforms")
    device_roles = _as_list(data, "device_roles")
    device_types = _as_list(data, "device_types")
    cluster_types = _as_list(data, "cluster_types")
    clusters = _as_list(data, "clusters")
    devices = _as_list(data, "devices")
    vms = _as_list(data, "vms")
    vlans = _as_list(data, "vlans")
    wireless_lans = _as_list(data, "wireless_lans")
    prefixes = _as_list(data, "prefixes")
    ip_addresses = _as_list(data, "ip_addresses")
    cables = _as_list(data, "cables")
    services = _as_list(data, "services")

    _unique(sites, lambda item, where: _slug(item, where), "sites")
    _unique(locations, lambda item, where: _slug(item, where), "locations")
    _unique(manufacturers, lambda item, where: _slug(item, where), "manufacturers")
    _unique(platforms, lambda item, where: _slug(item, where), "platforms")
    _unique(device_roles, lambda item, where: _slug(item, where), "device_roles")
    _unique(device_types, lambda item, where: _slug(item, where), "device_types")
    _unique(cluster_types, lambda item, where: _slug(item, where), "cluster_types")
    _unique(clusters, lambda item, where: _name(item, where), "clusters")
    _unique(devices, lambda item, where: _name(item, where), "devices")
    _unique(vms, lambda item, where: _name(item, where), "vms")

    for index, item in enumerate(sites):
        _check_status(item, f"sites[{index}]", "sites")

    site_slugs = {_slug(item, f"sites[{index}]") for index, item in enumerate(sites)}
    location_sites: dict[str, str] = {}
    for index, item in enumerate(locations):
        where = f"locations[{index}]"
        _name(item, where)
        _check_status(item, where, "locations")
        site = str(_require(item, "site", where))
        if site not in site_slugs:
            raise TopologyError(f"{where}: unknown site {site!r}")
        location_sites[_slug(item, where)] = site
    location_slugs = set(location_sites)
    manufacturer_slugs = {
        _slug(item, f"manufacturers[{index}]") for index, item in enumerate(manufacturers)
    }
    platform_slugs = {_slug(item, f"platforms[{index}]") for index, item in enumerate(platforms)}
    role_slugs = {_slug(item, f"device_roles[{index}]") for index, item in enumerate(device_roles)}
    type_slugs = {_slug(item, f"device_types[{index}]") for index, item in enumerate(device_types)}
    cluster_type_slugs = {
        _slug(item, f"cluster_types[{index}]") for index, item in enumerate(cluster_types)
    }
    cluster_names = {_name(item, f"clusters[{index}]") for index, item in enumerate(clusters)}
    cluster_sites = {
        _name(item, f"clusters[{index}]"): (
            str(item["site"]) if item.get("site") else None
        )
        for index, item in enumerate(clusters)
    }

    for index, item in enumerate(device_types):
        where = f"device_types[{index}]"
        _require(item, "model", where)
        manufacturer = str(_require(item, "manufacturer", where))
        if manufacturer not in manufacturer_slugs:
            raise TopologyError(f"{where}: unknown manufacturer {manufacturer!r}")
        if item.get("u_height") is not None:
            _as_int(item["u_height"], where, "u_height")

    for index, item in enumerate(platforms):
        where = f"platforms[{index}]"
        _name(item, where)
        if item.get("manufacturer") and str(item["manufacturer"]) not in manufacturer_slugs:
            raise TopologyError(f"{where}: unknown manufacturer {item['manufacturer']!r}")

    for index, item in enumerate(clusters):
        where = f"clusters[{index}]"
        _name(item, where)
        _check_status(item, where, "clusters")
        cluster_type = str(_require(item, "type", where))
        if cluster_type not in cluster_type_slugs:
            raise TopologyError(f"{where}: unknown cluster type {cluster_type!r}")
        if item.get("site") and str(item["site"]) not in site_slugs:
            raise TopologyError(f"{where}: unknown site {item['site']!r}")

    vlan_keys: set[tuple[str, int]] = set()
    vlan_vids: set[int] = set()
    for index, item in enumerate(vlans):
        where = f"vlans[{index}]"
        vid = _as_int(_require(item, "vid", where), where, "vid")
        if not 1 <= vid <= 4094:
            raise TopologyError(f"{where}: vid must be between 1 and 4094")
        _name(item, where)
        _check_status(item, where, "vlans")
        site = item.get("site")
        if site:
            site = str(site)
            if site not in site_slugs:
                raise TopologyError(f"{where}: unknown site {site!r}")
            if (site, vid) in vlan_keys:
                raise TopologyError(f"{where}: duplicate VLAN {vid} on site {site!r}")
            vlan_keys.add((site, vid))
        vlan_vids.add(vid)

    wireless_ssids: set[str] = set()
    _unique(
        wireless_lans,
        lambda item, where: (
            str(_require(item, "ssid", where)),
            str(item.get("site") or ""),
        ),
        "wireless_lans",
    )
    for index, item in enumerate(wireless_lans):
        where = f"wireless_lans[{index}]"
        ssid = str(_require(item, "ssid", where))
        _check_status(item, where, "wireless_lans")
        site = item.get("site")
        if site:
            site = str(site)
            if site not in site_slugs:
                raise TopologyError(f"{where}: unknown site {site!r}")
        vlan = _as_int(_require(item, "vlan", where), where, "vlan")
        if vlan not in vlan_vids:
            raise TopologyError(f"{where}: unknown VLAN {vlan}")
        if site and (site, vlan) not in vlan_keys:
            raise TopologyError(f"{where}: VLAN {vlan} is not declared on site {site!r}")
        if item.get("auth_type") and str(item["auth_type"]) not in WIRELESS_AUTH_TYPES:
            raise TopologyError(
                f"{where}: invalid auth_type {item['auth_type']!r} "
                f"(allowed: {', '.join(sorted(WIRELESS_AUTH_TYPES))})"
            )
        if item.get("auth_cipher") and str(item["auth_cipher"]) not in WIRELESS_AUTH_CIPHERS:
            raise TopologyError(
                f"{where}: invalid auth_cipher {item['auth_cipher']!r} "
                f"(allowed: {', '.join(sorted(WIRELESS_AUTH_CIPHERS))})"
            )
        wireless_ssids.add(ssid)

    interfaces: dict[tuple[str, str], set[str]] = defaultdict(set)
    for index, item in enumerate(devices):
        where = f"devices[{index}]"
        name = _name(item, where)
        _check_status(item, where, "devices")
        for key in ("site", "role", "device_type"):
            value = str(_require(item, key, where))
            allowed = {
                "site": site_slugs,
                "role": role_slugs,
                "device_type": type_slugs,
            }[key]
            if value not in allowed:
                raise TopologyError(f"{where}: unknown {key} {value!r}")
        if item.get("platform") and str(item["platform"]) not in platform_slugs:
            raise TopologyError(f"{where}: unknown platform {item['platform']!r}")
        if item.get("location"):
            location = str(item["location"])
            if location not in location_slugs:
                raise TopologyError(f"{where}: unknown location {location!r}")
            if location_sites[location] != str(item["site"]):
                raise TopologyError(
                    f"{where}: location {location!r} is not in site {item['site']!r}"
                )
        if item.get("cluster") and str(item["cluster"]) not in cluster_names:
            raise TopologyError(f"{where}: unknown cluster {item['cluster']!r}")
        declared = {
            str(iface.get("name"))
            for iface in _as_list(item, "interfaces")
            if isinstance(iface, dict) and iface.get("name")
        }
        for iface_index, iface in enumerate(_as_list(item, "interfaces")):
            if not isinstance(iface, dict):
                raise TopologyError(f"{where}.interfaces[{iface_index}] must be a mapping")
            iface_where = f"{where}.interfaces[{iface_index}]"
            iface_name = _validate_interface(
                iface,
                iface_where,
                declared,
                vlan_vids,
                vlan_keys,
                str(item["site"]),
                wireless_ssids,
                "device",
            )
            if iface_name in interfaces[("device", name)]:
                raise TopologyError(f"{where}: duplicate interface {iface_name!r}")
            interfaces[("device", name)].add(iface_name)

    for index, item in enumerate(vms):
        where = f"vms[{index}]"
        name = _name(item, where)
        _check_status(item, where, "vms")
        cluster = str(_require(item, "cluster", where))
        if cluster not in cluster_names:
            raise TopologyError(f"{where}: unknown cluster {cluster!r}")
        if item.get("role") and str(item["role"]) not in role_slugs:
            raise TopologyError(f"{where}: unknown role {item['role']!r}")
        if item.get("platform") and str(item["platform"]) not in platform_slugs:
            raise TopologyError(f"{where}: unknown platform {item['platform']!r}")
        for key in ("vcpus", "memory", "disk"):
            if item.get(key) is not None:
                _as_int(item[key], where, key)
        declared = {
            str(iface.get("name"))
            for iface in _as_list(item, "interfaces")
            if isinstance(iface, dict) and iface.get("name")
        }
        site = cluster_sites.get(cluster)
        for iface_index, iface in enumerate(_as_list(item, "interfaces")):
            if not isinstance(iface, dict):
                raise TopologyError(f"{where}.interfaces[{iface_index}] must be a mapping")
            iface_where = f"{where}.interfaces[{iface_index}]"
            iface_name = _validate_interface(
                iface,
                iface_where,
                declared,
                vlan_vids,
                vlan_keys,
                site,
                wireless_ssids,
                "vm",
            )
            if iface_name in interfaces[("vm", name)]:
                raise TopologyError(f"{where}: duplicate interface {iface_name!r}")
            interfaces[("vm", name)].add(iface_name)

    for index, item in enumerate(prefixes):
        where = f"prefixes[{index}]"
        try:
            ipaddress.ip_network(str(_require(item, "prefix", where)), strict=True)
        except ValueError as exc:
            raise TopologyError(f"{where}: invalid prefix: {exc}") from exc
        _check_status(item, where, "prefixes")
        site = item.get("site")
        if site and str(site) not in site_slugs:
            raise TopologyError(f"{where}: unknown site {site!r}")
        if item.get("vlan") is not None:
            vlan = _as_int(item["vlan"], where, "vlan")
            if vlan not in vlan_vids:
                raise TopologyError(f"{where}: unknown VLAN {vlan}")
            if site and (str(site), vlan) not in vlan_keys:
                raise TopologyError(f"{where}: VLAN {vlan} is not declared on site {site!r}")

    _unique(prefixes, lambda item, where: str(_require(item, "prefix", where)), "prefixes")
    _unique(ip_addresses, lambda item, where: str(_require(item, "address", where)), "ip_addresses")

    for index, item in enumerate(ip_addresses):
        where = f"ip_addresses[{index}]"
        try:
            ipaddress.ip_interface(str(_require(item, "address", where)))
        except ValueError as exc:
            raise TopologyError(f"{where}: invalid address: {exc}") from exc
        _check_status(item, where, "ip_addresses")
        device = item.get("device")
        vm = item.get("vm")
        if device and vm:
            raise TopologyError(f"{where}: declare at most one of 'device' or 'vm'")
        if not device and not vm:
            continue
        parent_kind = "device" if device else "vm"
        parent = str(device or vm)
        if parent not in {name for kind, name in interfaces if kind == parent_kind}:
            raise TopologyError(f"{where}: unknown {parent_kind} {parent!r}")
        iface = str(_require(item, "interface", where))
        if iface not in interfaces[(parent_kind, parent)]:
            raise TopologyError(f"{where}: {parent} has no declared interface {iface!r}")

    _unique(cables, lambda item, where: str(_require(item, "label", where)), "cables")
    for index, item in enumerate(cables):
        where = f"cables[{index}]"
        _require(item, "label", where)
        if item.get("type") is not None and str(item["type"]) not in CABLE_TYPES:
            raise TopologyError(
                f"{where}: invalid cable type {item['type']!r} "
                f"(allowed: {', '.join(sorted(CABLE_TYPES))})"
            )
        if item.get("status") is not None and str(item["status"]) not in LINK_STATUSES:
            raise TopologyError(
                f"{where}: invalid cable status {item['status']!r} "
                f"(allowed: {', '.join(sorted(LINK_STATUSES))})"
            )
        endpoints = []
        for key in ("a", "b"):
            endpoint = item.get(key)
            if not isinstance(endpoint, dict):
                raise TopologyError(f"{where}: '{key}' must be a mapping")
            device = str(_require(endpoint, "device", f"{where}.{key}"))
            iface = str(_require(endpoint, "interface", f"{where}.{key}"))
            if (device, iface) not in {
                (device_name, interface_name)
                for (kind, device_name), names in interfaces.items()
                if kind == "device"
                for interface_name in names
            }:
                raise TopologyError(
                    f"{where}: {key} references undeclared device interface {device}:{iface}"
                )
            endpoints.append((device, iface))
        if endpoints[0] == endpoints[1]:
            raise TopologyError(f"{where}: a and b must be different interfaces")

    _unique(
        services,
        lambda item, where: (
            str(_require(item, "name", where)),
            str(item.get("device") or item.get("vm") or ""),
            str(_require(item, "protocol", where)),
        ),
        "services",
    )
    for index, item in enumerate(services):
        where = f"services[{index}]"
        _name(item, where)
        protocol = str(_require(item, "protocol", where))
        if protocol not in {"tcp", "udp", "sctp"}:
            raise TopologyError(f"{where}: protocol must be tcp, udp or sctp")
        ports = item.get("ports")
        if ports is None:
            raise TopologyError(f"{where}: missing required 'ports'")
        if not isinstance(ports, list):
            ports = [ports]
        if not ports:
            raise TopologyError(f"{where}: 'ports' must not be empty")
        for port in ports:
            port_number = _as_int(port, where, "ports")
            if not 0 <= port_number <= 65535:
                raise TopologyError(f"{where}: invalid port {port!r}")
        device = item.get("device")
        vm = item.get("vm")
        if bool(device) == bool(vm):
            raise TopologyError(f"{where}: declare exactly one of 'device' or 'vm'")
        device_names = {_name(entry, f"devices[{i}]") for i, entry in enumerate(devices)}
        vm_names = {_name(entry, f"vms[{i}]") for i, entry in enumerate(vms)}
        if device and str(device) not in device_names:
            raise TopologyError(f"{where}: unknown device {device!r}")
        if vm and str(vm) not in vm_names:
            raise TopologyError(f"{where}: unknown virtual machine {vm!r}")


@dataclass
class Api:
    base_url: str
    token: str
    timeout: float = 30.0

    def _request(self, method: str, path: str, query=None, body=None):
        url = self.base_url.rstrip("/") + path
        if query:
            clean = {key: value for key, value in query.items() if value is not None}
            if clean:
                url += "?" + urllib.parse.urlencode(clean, doseq=True)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        request = urllib.request.Request(url, data=data, method=method)
        request.add_header("Authorization", f"Bearer {self.token}")
        request.add_header("Accept", "application/json")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
                return json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:500]
            raise ApiError(f"{method} {path} -> HTTP {exc.code}: {detail}") from exc
        except urllib.error.URLError as exc:
            raise ApiError(f"{method} {path} -> {exc.reason}") from exc

    def get_list(self, endpoint: str, query=None) -> list[dict[str, Any]]:
        payload = self._request("GET", endpoint, {**(query or {}), "limit": 0})
        return list(payload.get("results", []))

    def post(self, endpoint: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("POST", endpoint, body=body)

    def patch(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._request("PATCH", path, body=body)

    def delete(self, path: str) -> None:
        self._request("DELETE", path)


def _scalar(value: Any) -> Any:
    """Reduce a NetBox relation object to the value a payload compares against."""
    if isinstance(value, dict):
        if "id" in value:
            return value["id"]
        if "value" in value:
            return value["value"]
    return value


def _equal(current: Any, desired: Any) -> bool:
    """Compare a NetBox API value with a desired payload value."""
    if isinstance(desired, dict):
        if not isinstance(current, dict):
            return False
        return all(key in current and _equal(current[key], value) for key, value in desired.items())
    if isinstance(desired, list):
        if not isinstance(current, list) or len(current) != len(desired):
            return False
        if all(isinstance(item, dict) for item in desired):
            return all(any(_equal(candidate, item) for candidate in current) for item in desired)
        current_values = [_scalar(value) for value in current]
        desired_values = [_scalar(value) for value in desired]
        return sorted(current_values, key=str) == sorted(desired_values, key=str)
    if isinstance(current, dict):
        if "value" in current:
            return _equal(current["value"], desired)
        if "id" in current:
            return _equal(current["id"], desired)
        return False
    if isinstance(desired, bool):
        return current is desired
    return current == desired or str(current) == str(desired)


def _diff(current: dict[str, Any], desired: dict[str, Any]) -> dict[str, Any]:
    return {
        key: value
        for key, value in desired.items()
        if key not in current or not _equal(current[key], value)
    }


def _has_tag(current: dict[str, Any], tag: str) -> bool:
    for item in current.get("tags") or []:
        if isinstance(item, dict) and (item.get("slug") == tag or item.get("name") == tag):
            return True
    return False


class Reconciler:
    def __init__(self, base_url: str, token: str, timeout: float, check: bool, prune: bool):
        self.api = Api(base_url, token, timeout)
        self.check = check
        self.prune = prune
        self.cache: dict[tuple[str, tuple], list[dict[str, Any]]] = {}
        self.planned: dict[tuple[str, tuple], int] = {}
        self.desired: dict[str, set[int]] = defaultdict(set)
        self.actions: list[dict[str, Any]] = []
        self._synthetic_id = 0

    @staticmethod
    def _key(endpoint: str, query: dict[str, Any]) -> tuple[str, tuple]:
        return endpoint, tuple(sorted((str(key), str(value)) for key, value in query.items()))

    def _next_synthetic_id(self) -> int:
        self._synthetic_id -= 1
        return self._synthetic_id

    def _record(self, action: str, label: str, fields=None) -> None:
        entry: dict[str, Any] = {"action": action, "object": label}
        if fields:
            entry["fields"] = sorted(fields)
        self.actions.append(entry)

    @staticmethod
    def _planned_parent(query: dict[str, Any]) -> bool:
        """True when a filter carries a synthetic id for an object still to be created."""
        return any(isinstance(value, int) and value <= 0 for value in query.values())

    def find(self, endpoint: str, query: dict[str, Any]) -> list[dict[str, Any]]:
        key = self._key(endpoint, query)
        if key not in self.cache:
            # A planned parent only has a synthetic id, which no stored row can carry.
            self.cache[key] = [] if self._planned_parent(query) else self.api.get_list(endpoint, query)
        return self.cache[key]

    def resolve(self, endpoint: str, query: dict[str, Any], label: str) -> int:
        rows = self.find(endpoint, query)
        if len(rows) == 1:
            return rows[0]["id"]
        if len(rows) == 0:
            planned = self.planned.get(self._key(endpoint, query))
            if planned is not None:
                return planned
            raise TopologyError(f"referenced {label} does not exist; declare it before its dependants")
        raise TopologyError(f"ambiguous {label}: {len(rows)} matches")

    def upsert(self, endpoint: str, query: dict[str, Any], payload: dict[str, Any], label: str):
        rows = self.find(endpoint, query)
        if len(rows) > 1:
            raise TopologyError(f"ambiguous {label}: {len(rows)} matches")
        key = self._key(endpoint, query)
        if rows:
            current = rows[0]
            patch = _diff(current, {field: value for field, value in payload.items() if field != "tags"})
            if not _has_tag(current, TAG):
                patch["add_tags"] = [{"name": TAG}]
            if patch:
                self._record("update", label, patch)
                if not self.check:
                    patched = self.api.patch(f"{endpoint}{current['id']}/", patch)
                    if patched:
                        current = patched
            self.cache[key] = [current]
            self.planned[key] = current["id"]
            self.desired[endpoint].add(current["id"])
            return current
        self._record("create", label)
        if self.check:
            obj = {"id": self._next_synthetic_id(), **payload}
        else:
            obj = self.api.post(endpoint, payload)
        self.cache[key] = [obj]
        self.planned[key] = obj["id"]
        self.desired[endpoint].add(obj["id"])
        return obj

    def ensure_tag(self) -> None:
        rows = self.api.get_list("/api/extras/tags/", {"slug": TAG})
        if rows:
            return
        self._record("create", f"tag {TAG}")
        if not self.check:
            self.api.post(
                "/api/extras/tags/",
                {
                    "name": TAG,
                    "slug": TAG,
                    "color": TAG_COLOR,
                    "description": "Managed by the iac NetBox topology reconciler",
                },
            )

    def _tags(self) -> list[dict[str, str]]:
        return [{"name": TAG}]

    def _site_id(self, slug: str) -> int:
        return self.resolve("/api/dcim/sites/", {"slug": slug}, f"site {slug!r}")

    def _location_id(self, slug: str) -> int:
        return self.resolve("/api/dcim/locations/", {"slug": slug}, f"location {slug!r}")

    def _manufacturer_id(self, slug: str) -> int:
        return self.resolve(
            "/api/dcim/manufacturers/", {"slug": slug}, f"manufacturer {slug!r}"
        )

    def _platform_id(self, slug: str) -> int:
        return self.resolve("/api/dcim/platforms/", {"slug": slug}, f"platform {slug!r}")

    def _role_id(self, slug: str) -> int:
        return self.resolve("/api/dcim/device-roles/", {"slug": slug}, f"device role {slug!r}")

    def _device_type_id(self, slug: str) -> int:
        return self.resolve(
            "/api/dcim/device-types/", {"slug": slug}, f"device type {slug!r}"
        )

    def _cluster_type_id(self, slug: str) -> int:
        return self.resolve(
            "/api/virtualization/cluster-types/", {"slug": slug}, f"cluster type {slug!r}"
        )

    def _cluster_id(self, name: str) -> int:
        return self.resolve(
            "/api/virtualization/clusters/", {"name": name}, f"cluster {name!r}"
        )

    def _vlan_id(self, vid: int, site_slug: str | None) -> int:
        query = {"vid": vid}
        if site_slug:
            query["site_id"] = self._site_id(site_slug)
        return self.resolve("/api/ipam/vlans/", query, f"VLAN {vid}")

    def _device_id(self, name: str) -> int:
        return self.resolve("/api/dcim/devices/", {"name": name}, f"device {name!r}")

    def _vm_id(self, name: str) -> int:
        return self.resolve(
            "/api/virtualization/virtual-machines/", {"name": name}, f"virtual machine {name!r}"
        )

    def _wireless_lan_id(self, ssid: str, site_slug: str | None) -> int:
        query: dict[str, Any] = {"ssid": ssid}
        if site_slug:
            query["site_id"] = self._site_id(site_slug)
        return self.resolve("/api/wireless/wireless-lans/", query, f"wireless LAN {ssid!r}")

    def _interface_id(self, kind: str, parent: str, name: str) -> int:
        if kind == "device":
            return self.resolve(
                "/api/dcim/interfaces/",
                {"device_id": self._device_id(parent), "name": name},
                f"interface {parent}:{name}",
            )
        return self.resolve(
            "/api/virtualization/interfaces/",
            {"virtual_machine_id": self._vm_id(parent), "name": name},
            f"VM interface {parent}:{name}",
        )

    def reconcile(self, topology: dict[str, Any]) -> None:
        for index, item in enumerate(_as_list(topology, "sites")):
            slug = _slug(item, f"sites[{index}]")
            name = _name(item, f"sites[{index}]")
            self.upsert(
                "/api/dcim/sites/",
                {"slug": slug},
                {
                    "name": name,
                    "slug": slug,
                    "status": item.get("status", "active"),
                    "description": item.get("description", ""),
                    "tags": self._tags(),
                },
                f"site {name}",
            )

        for index, item in enumerate(_as_list(topology, "locations")):
            where = f"locations[{index}]"
            slug = _slug(item, where)
            name = _name(item, where)
            self.upsert(
                "/api/dcim/locations/",
                {"slug": slug},
                {
                    "name": name,
                    "slug": slug,
                    "site": self._site_id(str(_require(item, "site", where))),
                    "status": item.get("status", "active"),
                    "description": item.get("description", ""),
                    "tags": self._tags(),
                },
                f"location {name}",
            )

        for index, item in enumerate(_as_list(topology, "manufacturers")):
            slug = _slug(item, f"manufacturers[{index}]")
            name = _name(item, f"manufacturers[{index}]")
            self.upsert(
                "/api/dcim/manufacturers/",
                {"slug": slug},
                {"name": name, "slug": slug, "description": item.get("description", ""), "tags": self._tags()},
                f"manufacturer {name}",
            )

        for index, item in enumerate(_as_list(topology, "platforms")):
            slug = _slug(item, f"platforms[{index}]")
            name = _name(item, f"platforms[{index}]")
            payload = {
                "name": name,
                "slug": slug,
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if item.get("manufacturer"):
                payload["manufacturer"] = self._manufacturer_id(str(item["manufacturer"]))
            self.upsert("/api/dcim/platforms/", {"slug": slug}, payload, f"platform {name}")

        for index, item in enumerate(_as_list(topology, "device_roles")):
            slug = _slug(item, f"device_roles[{index}]")
            name = _name(item, f"device_roles[{index}]")
            self.upsert(
                "/api/dcim/device-roles/",
                {"slug": slug},
                {
                    "name": name,
                    "slug": slug,
                    "color": item.get("color", "9e9e9e"),
                    "vm_role": bool(item.get("vm_role", False)),
                    "description": item.get("description", ""),
                    "tags": self._tags(),
                },
                f"device role {name}",
            )

        for index, item in enumerate(_as_list(topology, "device_types")):
            where = f"device_types[{index}]"
            slug = _slug(item, where)
            model = str(_require(item, "model", where))
            self.upsert(
                "/api/dcim/device-types/",
                {"slug": slug},
                {
                    "manufacturer": self._manufacturer_id(str(_require(item, "manufacturer", where))),
                    "model": model,
                    "slug": slug,
                    "u_height": int(item.get("u_height", 1)),
                    "description": item.get("description", ""),
                    "tags": self._tags(),
                },
                f"device type {model}",
            )

        for index, item in enumerate(_as_list(topology, "cluster_types")):
            slug = _slug(item, f"cluster_types[{index}]")
            name = _name(item, f"cluster_types[{index}]")
            self.upsert(
                "/api/virtualization/cluster-types/",
                {"slug": slug},
                {"name": name, "slug": slug, "description": item.get("description", ""), "tags": self._tags()},
                f"cluster type {name}",
            )

        for index, item in enumerate(_as_list(topology, "clusters")):
            where = f"clusters[{index}]"
            name = _name(item, where)
            payload = {
                "name": name,
                "type": self._cluster_type_id(str(_require(item, "type", where))),
                "status": item.get("status", "active"),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if item.get("site"):
                payload["scope_type"] = "dcim.site"
                payload["scope_id"] = self._site_id(str(item["site"]))
            self.upsert("/api/virtualization/clusters/", {"name": name}, payload, f"cluster {name}")

        for index, item in enumerate(_as_list(topology, "vlans")):
            where = f"vlans[{index}]"
            vid = int(_require(item, "vid", where))
            name = _name(item, where)
            payload = {
                "vid": vid,
                "name": name,
                "status": item.get("status", "active"),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            query: dict[str, Any] = {"vid": vid}
            if item.get("site"):
                payload["site"] = self._site_id(str(item["site"]))
                query["site_id"] = payload["site"]
            self.upsert("/api/ipam/vlans/", query, payload, f"VLAN {vid} {name}")

        for index, item in enumerate(_as_list(topology, "wireless_lans")):
            where = f"wireless_lans[{index}]"
            ssid = str(_require(item, "ssid", where))
            payload = {
                "ssid": ssid,
                "vlan": self._vlan_id(
                    int(_require(item, "vlan", where)),
                    str(item["site"]) if item.get("site") else None,
                ),
                "status": item.get("status", "active"),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if item.get("site"):
                payload["scope_type"] = "dcim.site"
                payload["scope_id"] = self._site_id(str(item["site"]))
            for key in ("auth_type", "auth_cipher"):
                if item.get(key):
                    payload[key] = str(item[key])
            query = {"ssid": ssid}
            if item.get("site"):
                query["site_id"] = self._site_id(str(item["site"]))
            self.upsert("/api/wireless/wireless-lans/", query, payload, f"wireless LAN {ssid}")

        for index, item in enumerate(_as_list(topology, "devices")):
            where = f"devices[{index}]"
            name = _name(item, where)
            site = str(_require(item, "site", where))
            payload = {
                "name": name,
                "site": self._site_id(site),
                "device_type": self._device_type_id(str(_require(item, "device_type", where))),
                "role": self._role_id(str(_require(item, "role", where))),
                "status": item.get("status", "active"),
                "serial": item.get("serial", ""),
                "asset_tag": item.get("asset_tag", None),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if item.get("platform"):
                payload["platform"] = self._platform_id(str(item["platform"]))
            if item.get("location"):
                payload["location"] = self._location_id(str(item["location"]))
            if item.get("cluster"):
                payload["cluster"] = self._cluster_id(str(item["cluster"]))
            if payload["asset_tag"] is None:
                del payload["asset_tag"]
            device = self.upsert("/api/dcim/devices/", {"name": name}, payload, f"device {name}")
            for iface_index, iface in enumerate(_as_list(item, "interfaces")):
                iface_where = f"{where}.interfaces[{iface_index}]"
                iface_name = str(_require(iface, "name", iface_where))
                iface_payload = {
                    "device": device["id"],
                    "name": iface_name,
                    "type": iface.get("type", "other"),
                    "enabled": bool(iface.get("enabled", True)),
                    "mgmt_only": bool(iface.get("mgmt_only", False)),
                    "description": iface.get("description", ""),
                    "tags": self._tags(),
                }
                for key in ("mtu", "speed", "duplex", "mode"):
                    if iface.get(key) is not None:
                        iface_payload[key] = iface[key]
                if "untagged_vlan" in iface:
                    if iface["untagged_vlan"] is None:
                        iface_payload["untagged_vlan"] = None
                    else:
                        iface_payload["untagged_vlan"] = self._vlan_id(int(iface["untagged_vlan"]), site)
                if "tagged_vlans" in iface:
                    iface_payload["tagged_vlans"] = [
                        self._vlan_id(int(vid), site) for vid in iface["tagged_vlans"]
                    ]
                if "wireless_lans" in iface:
                    iface_payload["wireless_lans"] = [
                        self._wireless_lan_id(str(ssid), site) for ssid in iface["wireless_lans"]
                    ]
                self.upsert(
                    "/api/dcim/interfaces/",
                    {"device_id": device["id"], "name": iface_name},
                    iface_payload,
                    f"interface {name}:{iface_name}",
                )
            for iface_index, iface in enumerate(_as_list(item, "interfaces")):
                iface_where = f"{where}.interfaces[{iface_index}]"
                iface_name = str(_require(iface, "name", iface_where))
                extra: dict[str, Any] = {}
                if iface.get("parent"):
                    extra["parent"] = self._interface_id("device", name, str(iface["parent"]))
                if iface.get("bridge"):
                    extra["bridge"] = self._interface_id("device", name, str(iface["bridge"]))
                if iface.get("mac_address"):
                    mac = self.upsert(
                        "/api/dcim/mac-addresses/",
                        {"mac_address": str(iface["mac_address"]).upper()},
                        {
                            "mac_address": str(iface["mac_address"]).upper(),
                            "assigned_object_type": "dcim.interface",
                            "assigned_object_id": self._interface_id("device", name, iface_name),
                            "description": f"{name}:{iface_name}",
                            "tags": self._tags(),
                        },
                        f"MAC {iface['mac_address']}",
                    )
                    extra["primary_mac_address"] = mac["id"]
                if extra:
                    self.upsert(
                        "/api/dcim/interfaces/",
                        {"device_id": device["id"], "name": iface_name},
                        extra,
                        f"interface {name}:{iface_name}",
                    )

        cluster_sites = {
            _name(cluster, f"clusters[{index}]"): (
                str(cluster["site"]) if cluster.get("site") else None
            )
            for index, cluster in enumerate(_as_list(topology, "clusters"))
        }
        for index, item in enumerate(_as_list(topology, "vms")):
            where = f"vms[{index}]"
            name = _name(item, where)
            vm_site = cluster_sites.get(str(item["cluster"]))
            payload = {
                "name": name,
                "cluster": self._cluster_id(str(_require(item, "cluster", where))),
                "status": item.get("status", "active"),
                "vcpus": int(item.get("vcpus", 1)),
                "memory": int(item.get("memory", 512)),
                "disk": int(item.get("disk", 10)),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if item.get("role"):
                payload["role"] = self._role_id(str(item["role"]))
            if item.get("platform"):
                payload["platform"] = self._platform_id(str(item["platform"]))
            vm = self.upsert(
                "/api/virtualization/virtual-machines/", {"name": name}, payload, f"virtual machine {name}"
            )
            for iface_index, iface in enumerate(_as_list(item, "interfaces")):
                iface_where = f"{where}.interfaces[{iface_index}]"
                iface_name = str(_require(iface, "name", iface_where))
                iface_payload = {
                    "virtual_machine": vm["id"],
                    "name": iface_name,
                    "enabled": bool(iface.get("enabled", True)),
                    "description": iface.get("description", ""),
                    "tags": self._tags(),
                }
                for key in ("mtu", "mode"):
                    if iface.get(key) is not None:
                        iface_payload[key] = iface[key]
                if "untagged_vlan" in iface:
                    if iface["untagged_vlan"] is None:
                        iface_payload["untagged_vlan"] = None
                    else:
                        iface_payload["untagged_vlan"] = self._vlan_id(
                            int(iface["untagged_vlan"]), vm_site
                        )
                if "tagged_vlans" in iface:
                    iface_payload["tagged_vlans"] = [
                        self._vlan_id(int(vid), vm_site) for vid in iface["tagged_vlans"]
                    ]
                self.upsert(
                    "/api/virtualization/interfaces/",
                    {"virtual_machine_id": vm["id"], "name": iface_name},
                    iface_payload,
                    f"VM interface {name}:{iface_name}",
                )
            for iface_index, iface in enumerate(_as_list(item, "interfaces")):
                iface_where = f"{where}.interfaces[{iface_index}]"
                iface_name = str(_require(iface, "name", iface_where))
                extra = {}
                if iface.get("parent"):
                    extra["parent"] = self._interface_id("vm", name, str(iface["parent"]))
                if iface.get("bridge"):
                    extra["bridge"] = self._interface_id("vm", name, str(iface["bridge"]))
                if iface.get("mac_address"):
                    mac = self.upsert(
                        "/api/dcim/mac-addresses/",
                        {"mac_address": str(iface["mac_address"]).upper()},
                        {
                            "mac_address": str(iface["mac_address"]).upper(),
                            "assigned_object_type": "virtualization.vminterface",
                            "assigned_object_id": self._interface_id("vm", name, iface_name),
                            "description": f"{name}:{iface_name}",
                            "tags": self._tags(),
                        },
                        f"MAC {iface['mac_address']}",
                    )
                    extra["primary_mac_address"] = mac["id"]
                if extra:
                    self.upsert(
                        "/api/virtualization/interfaces/",
                        {"virtual_machine_id": vm["id"], "name": iface_name},
                        extra,
                        f"VM interface {name}:{iface_name}",
                    )

        for index, item in enumerate(_as_list(topology, "prefixes")):
            where = f"prefixes[{index}]"
            prefix = str(_require(item, "prefix", where))
            payload = {
                "prefix": prefix,
                "status": item.get("status", "active"),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if item.get("site"):
                payload["scope_type"] = "dcim.site"
                payload["scope_id"] = self._site_id(str(item["site"]))
            if item.get("vlan") is not None:
                payload["vlan"] = self._vlan_id(int(item["vlan"]), str(item["site"]) if item.get("site") else None)
            self.upsert("/api/ipam/prefixes/", {"prefix": prefix}, payload, f"prefix {prefix}")

        for index, item in enumerate(_as_list(topology, "ip_addresses")):
            where = f"ip_addresses[{index}]"
            address = str(_require(item, "address", where))
            device = item.get("device")
            vm = item.get("vm")
            payload = {
                "address": address,
                "status": item.get("status", "active"),
                "dns_name": item.get("dns_name", ""),
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            if device or vm:
                parent = str(device or vm)
                iface = str(_require(item, "interface", where))
                if device:
                    assigned_object_type = "dcim.interface"
                    assigned_object_id = self.resolve(
                        "/api/dcim/interfaces/",
                        {"device_id": self._device_id(parent), "name": iface},
                        f"interface {parent}:{iface}",
                    )
                else:
                    assigned_object_type = "virtualization.vminterface"
                    assigned_object_id = self.resolve(
                        "/api/virtualization/interfaces/",
                        {"virtual_machine_id": self._vm_id(parent), "name": iface},
                        f"interface {parent}:{iface}",
                    )
                payload["assigned_object_type"] = assigned_object_type
                payload["assigned_object_id"] = assigned_object_id
            self.upsert("/api/ipam/ip-addresses/", {"address": address}, payload, f"IP {address}")

        for index, item in enumerate(_as_list(topology, "cables")):
            where = f"cables[{index}]"
            label = str(_require(item, "label", where))
            terminations = []
            for key in ("a", "b"):
                endpoint = item[key]
                terminations.append(
                    {
                        "object_type": "dcim.interface",
                        "object_id": self._interface_id(
                            "device", str(endpoint["device"]), str(endpoint["interface"])
                        ),
                    }
                )
            payload = {
                "label": label,
                "type": item.get("type", "cat6"),
                "status": item.get("status", "connected"),
                "description": item.get("description", ""),
                "a_terminations": [terminations[0]],
                "b_terminations": [terminations[1]],
                "tags": self._tags(),
            }
            self.upsert("/api/dcim/cables/", {"label": label}, payload, f"cable {label}")

        for index, item in enumerate(_as_list(topology, "services")):
            where = f"services[{index}]"
            name = _name(item, where)
            ports = item.get("ports")
            if not isinstance(ports, list):
                ports = [ports]
            payload = {
                "name": name,
                "protocol": str(_require(item, "protocol", where)),
                "ports": [int(port) for port in ports],
                "description": item.get("description", ""),
                "tags": self._tags(),
            }
            device = item.get("device")
            vm = item.get("vm")
            query: dict[str, Any] = {"name": name}
            if device:
                parent_type = "dcim.device"
                parent_id = self._device_id(str(device))
                query["device_id"] = parent_id
            else:
                parent_type = "virtualization.virtualmachine"
                parent_id = self._vm_id(str(vm))
                query["virtual_machine_id"] = parent_id
            payload["parent_object_type"] = parent_type
            payload["parent_object_id"] = parent_id
            self.upsert("/api/ipam/services/", query, payload, f"service {name}")

    def prune_undeclared(self) -> None:
        for endpoint, label in reversed(KINDS):
            rows = self.api.get_list(endpoint, {"tag": TAG})
            keep = self.desired.get(endpoint, set())
            for row in rows:
                if row["id"] in keep:
                    continue
                self._record("delete", f"{label} {row.get('display', row['id'])}")
                if not self.check:
                    self.api.delete(f"{endpoint}{row['id']}/")


KINDS = (
    ("/api/dcim/sites/", "site"),
    ("/api/dcim/locations/", "location"),
    ("/api/dcim/manufacturers/", "manufacturer"),
    ("/api/dcim/platforms/", "platform"),
    ("/api/dcim/device-roles/", "device role"),
    ("/api/dcim/device-types/", "device type"),
    ("/api/virtualization/cluster-types/", "cluster type"),
    ("/api/virtualization/clusters/", "cluster"),
    ("/api/ipam/vlans/", "VLAN"),
    ("/api/wireless/wireless-lans/", "wireless LAN"),
    ("/api/dcim/devices/", "device"),
    ("/api/dcim/interfaces/", "interface"),
    ("/api/dcim/mac-addresses/", "MAC address"),
    ("/api/virtualization/virtual-machines/", "virtual machine"),
    ("/api/virtualization/interfaces/", "VM interface"),
    ("/api/ipam/prefixes/", "prefix"),
    ("/api/ipam/ip-addresses/", "IP address"),
    ("/api/dcim/cables/", "cable"),
    ("/api/ipam/services/", "service"),
)


def load_topology(path: str | Path) -> dict[str, Any]:
    if yaml is None:  # pragma: no cover
        raise TopologyError("PyYAML is required to read the topology file")
    file_path = Path(path)
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise TopologyError(f"cannot read {file_path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise TopologyError(f"invalid YAML in {file_path}: {exc}") from exc
    validate_topology(data)
    return data


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True, help="NetBox base URL, e.g. https://netbox.example")
    parser.add_argument("--file", required=True, help="Path to topology.yml or its rendered template")
    parser.add_argument("--token-file", help="File holding the API token (mode 0600)")
    parser.add_argument("--token-env", default="NETBOX_API_TOKEN", help="Environment variable holding the API token")
    parser.add_argument("--timeout", type=float, default=30.0, help="HTTP timeout in seconds")
    parser.add_argument("--check", action="store_true", help="Read only; print the planned changes")
    parser.add_argument("--no-prune", dest="prune", action="store_false", help="Keep managed objects not declared")
    parser.set_defaults(prune=True)
    args = parser.parse_args(argv)

    try:
        topology = load_topology(args.file)
        if args.token_file:
            try:
                token = Path(args.token_file).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise TopologyError(f"cannot read the token file: {exc}") from exc
        else:
            token = os.environ.get(args.token_env, "").strip()
        if not token:
            raise TopologyError("API token is missing (use --token-file or the token environment variable)")
        reconciler = Reconciler(args.base_url, token, args.timeout, args.check, args.prune)
        reconciler.ensure_tag()
        reconciler.reconcile(topology)
        if args.prune:
            reconciler.prune_undeclared()
    except TopologyError as exc:
        print(json.dumps({"changed": False, "error": str(exc)}, sort_keys=True))
        print(f"netbox_topology: {exc}", file=sys.stderr)
        return 2

    counts = defaultdict(int)
    for action in reconciler.actions:
        counts[action["action"]] += 1
    summary = {
        "changed": bool(reconciler.actions),
        "created": counts["create"],
        "updated": counts["update"],
        "deleted": counts["delete"],
        "actions": reconciler.actions,
    }
    print(json.dumps(summary, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
