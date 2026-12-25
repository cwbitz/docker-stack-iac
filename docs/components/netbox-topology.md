# NetBox topology

NetBox Community has no built-in topology graph. The `netbox` stack runs the
official `ghcr.io/netbox-community/netbox` image with no plugins; NetBox stays
the source of truth and Shumoku serves the topology view from its REST API (see
[shumoku.md](shumoku.md)). A NetBox upgrade is an image bump only.

The API data is physical: NetBox has no virtual cable between a VM and its
hypervisor, so VMs and VM interfaces stay in the Virtualization and IPAM views.
Shumoku draws a VM beside its host when the VM names a device or when its cluster
has exactly one member device. A device `cluster` declares that membership, so
assigning the hypervisor to its cluster lets Shumoku draw the hosted VMs with the
host. Their VLAN membership, MAC address and IP addresses are still recorded.
Racks and circuits remain out of scope until the real U positions, patch panels
and provider circuit IDs are known.

NetBox does not import a declarative file by itself: the `initializers` feature
was removed from the netbox-docker image and now lives in the third-party
`netbox-initializers` plugin, which only creates missing objects (it never
updates or deletes). This project therefore applies its own desired state:

- **File**: `inventory/host_vars/<host>/.config/netbox/topology.yml`
  (template: `inventory/host_vars/example/.config/netbox/topology.yml`),
  or `topology.yml.j2` when the file should be rendered with inventory
  variables (for example `dns_name: app-1.{{ domain_name }}`) before it reaches
  the reconciler. Only one of the two may exist. The `.j2` source is rendered
  to a temporary file on the control node and removed after the run; the
  rendered output is never stored in the repository or the host config. Keep
  external zones and operator data as literals. Both files are operator-owned,
  gitignored for real hosts, and yamllint-excluded.
- **Applier**: `roles/dev/tasks/netbox_topology.yml` calls
  `scripts/netbox_topology.py` over the NetBox REST API after the stack is
  deployed. It only writes data; it requires no plugin and no image build.
- **Image**: the stack runs the pinned upstream `netbox_version` image through
  the registry mirror; the project builds no derived image. The stack directory
  holds only `.env`, `.env.sha256` and `docker-compose.yml`.
- **Tag**: every object the reconciler creates carries the `iac-managed` tag.
  Pruning deletes only `iac-managed` objects that the YAML no longer declares, so
  hand-created NetBox data and manually added tags are preserved.
- **Order**: sites → locations → manufacturers → platforms → device roles →
  device types → cluster types → clusters → VLANs → wireless LANs →
  devices/interfaces → VMs/VM interfaces → prefixes → IP addresses → cables →
  services. Pruning runs in reverse.
- **Check mode**: `--check` still reads NetBox and reports the planned
  create/update/delete actions; it never writes. A new object receives a
  synthetic ID so its declared children can still be planned.

## Schema

The file is a mapping with these optional lists (all keys below the top level
are validated before any API call):

| Key | Object |
|---|---|
| `sites` | site (`name`, `slug`, `status`, `description`) |
| `locations` | location (`name`, `slug`, `site`, optional `status`, `description`) |
| `manufacturers` | manufacturer (`name`, `slug`) |
| `platforms` | platform (`name`, `slug`, optional `manufacturer`) |
| `device_roles` | role (`name`, `slug`, `color`, `vm_role`) |
| `device_types` | device type (`manufacturer`, `model`, `slug`, `u_height`) |
| `cluster_types` | cluster type (`name`, `slug`) |
| `clusters` | cluster (`name`, `type`, optional `site`) |
| `vlans` | VLAN (`vid`, `name`, optional `site`, `status`) |
| `wireless_lans` | SSID (`ssid`, `vlan`, optional `site`, `auth_type`, `auth_cipher`, `status`) |
| `devices` | device + nested `interfaces` |
| `vms` | virtual machine + nested `interfaces` |
| `prefixes` | prefix (`prefix`, optional `site`, optional `vlan`) |
| `ip_addresses` | IP address, optionally assigned through `device`/`vm` + `interface` |
| `cables` | cable (`label`, `a`, `b`, `type`, `status`, `description`) |
| `services` | service (`name`, `protocol`, `ports`, one of `device`/`vm`) |

Devices reference a site, optional location (same site), role, device type and
optional platform/cluster by their declared slug or name (clusters by name, as
for VMs). VMs reference a cluster, role and platform. A device `cluster` records
which cluster hosts it (for a hypervisor), so Shumoku can place its VMs under
the host. References use the same names as the objects declared in the file; an
undeclared reference fails the run before the first API call.

An interface entry is `{name, type, enabled, mgmt_only, description}` for a
device (`type` defaults to `other`) and `{name, enabled, description}` for a VM:
NetBox 4.7 exposes no type on a virtual interface, so declaring one is rejected.
An interface also accepts the physical/logical detail: `mac_address`, `mtu`,
`speed` (Kbps), `duplex`, `mode` (`access`, `tagged`, `tagged-all`, `q-in-q`),
`untagged_vlan`, `tagged_vlans`, `parent` and `bridge` (both name another
interface on the same device/VM), and `wireless_lans` (device interfaces only,
one or more declared SSIDs). Set `untagged_vlan: null` to clear the native
VLAN when a port changes to tagged-only mode; an access port can declare
`tagged_vlans: []` to clear tagged membership. An IP address entry is
`{address, status, dns_name, description}` plus either `device`/`interface` or
`vm`/`interface`; an address with neither is valid (e.g. a reserved address).

A cable entry names two device interfaces:
`a: {device: router-1, interface: eth0}`, `b: {device: sw-core-1, interface: port1}`.
`label` is the stable key, `type` is a NetBox cable type (`cat6`, `cat6a`,
`mmf`, ...), and `status` is `connected`, `planned` or `decommissioning`.
Cables connect `dcim.Interface` objects only; VM interfaces cannot be cable
endpoints.

A wireless LAN entry declares one SSID and its VLAN. The reconciler never
stores the pre-shared key (`auth_psk`); it records only `auth_type`
(`open`, `wep`, `wpa-personal`, `wpa-enterprise`) and `auth_cipher`
(`auto`, `tkip`, `aes`). Attach it to the AP's radio interfaces through
`interfaces[].wireless_lans`.

Every `status` is validated against the NetBox choice list of its object type
before the first API call, so a value NetBox would reject fails the run up
front (for example IP addresses accept `active`, `reserved`, `deprecated`,
`dhcp` and `slaac`).

## Credentials

The stack needs `API_TOKEN_PEPPER_1` for v2 API tokens. The control node
generates `vault_netbox_api_token_pepper` once (64 hex characters, never
rotated implicitly). On the first topology run the role provisions a token
through `/api/users/tokens/provision/` using the superuser password, composes
the `nbt_<key>.<token>` value and stores it as `vault_netbox_api_token`.

A lost or revoked token is rotated with `make rotate vault_netbox_api_token HOST=<host>` (its policy is `delete-redeploy`, so the deploy provisions a new token), or by deleting `vault_netbox_api_token` from the host vault and re-running the netbox tag. Deleting
the pepper invalidates every existing v2 token in that NetBox database. If the
superuser password was changed in the web UI, update
`vault_netbox_superuser_password` before the first topology run, because the
provisioning call authenticates with it.

## Scope

Racks, circuits, patch panels and power are intentionally absent: the file does
not model them until the physical data (U positions, port-to-port mappings and
provider circuit IDs) is known. They are never inferred from the firewall or
monitoring configuration. The external switch and ONT are declared as generic
devices so the router, AP, hypervisor and WAN path have real cable endpoints;
their physical port numbers are a logical map and must be confirmed on site.
