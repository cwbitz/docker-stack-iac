# NetBox topology

NetBox does not import a declarative file by itself: the `initializers` feature
was removed from the netbox-docker image and now lives in the third-party
`netbox-initializers` plugin, which only creates missing objects (it never
updates or deletes). This project therefore applies its own desired state:

- **File**: `inventory/host_vars/<host>/.config/netbox/topology.yml`
  (template: `inventory/host_vars/example/.config/netbox/topology.yml`).
  It is operator-owned, gitignored for real hosts, and yamllint-excluded.
- **Applier**: `roles/dev/tasks/netbox_topology.yml` calls
  `scripts/netbox_topology.py` over the NetBox REST API after the stack is
  deployed. No plugin, custom image or extra Ansible collection is used.
- **Tag**: every object the reconciler creates carries the `iac-managed` tag.
  Pruning deletes only `iac-managed` objects that the YAML no longer declares, so
  hand-created NetBox data and manually added tags are preserved.
- **Order**: sites → manufacturers → platforms → device roles → device types →
  cluster types → clusters → devices/interfaces → VMs/VM interfaces → VLANs →
  prefixes → IP addresses → services. Pruning runs in reverse.
- **Check mode**: `--check` still reads NetBox and reports the planned
  create/update/delete actions; it never writes. A new object receives a
  synthetic ID so its declared children can still be planned.

## Schema

The file is a mapping with these optional lists (all keys below the top level
are validated before any API call):

| Key | Object |
|---|---|
| `sites` | site (`name`, `slug`, `status`, `description`) |
| `manufacturers` | manufacturer (`name`, `slug`) |
| `platforms` | platform (`name`, `slug`, optional `manufacturer`) |
| `device_roles` | role (`name`, `slug`, `color`, `vm_role`) |
| `device_types` | device type (`manufacturer`, `model`, `slug`, `u_height`) |
| `cluster_types` | cluster type (`name`, `slug`) |
| `clusters` | cluster (`name`, `type`, optional `site`) |
| `devices` | device + nested `interfaces` |
| `vms` | virtual machine + nested `interfaces` |
| `vlans` | VLAN (`vid`, `name`, optional `site`) |
| `prefixes` | prefix (`prefix`, optional `site`, optional `vlan`) |
| `ip_addresses` | IP address, optionally assigned through `device`/`vm` + `interface` |
| `services` | service (`name`, `protocol`, `ports`, one of `device`/`vm`) |

Devices reference a site, role, device type and optional platform by their
declared slug. VMs reference a cluster, role and platform. References use the
same names as the objects declared in the file; an undeclared reference fails
the run before the first API call.

An interface entry is `{name, type, enabled, mgmt_only, description}` for a
device (`type` defaults to `other`) and `{name, enabled, description}` for a VM:
NetBox 4.7 exposes no type on a virtual interface, so declaring one is rejected.
An IP address entry is `{address, status, dns_name, description}` plus either
`device`/`interface` or `vm`/`interface`; an address with neither is valid
(e.g. a reserved address).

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

A lost or revoked token is not rotated automatically: delete
`vault_netbox_api_token` from the host vault and re-run the netbox tag. Deleting
the pepper invalidates every existing v2 token in that NetBox database. If the
superuser password was changed in the web UI, update
`vault_netbox_superuser_password` before the first topology run, because the
provisioning call authenticates with it.

## Scope

Racks and cables are intentionally absent: the file does not model them until
the physical data (U positions and port-to-port mappings) is known. They are
never inferred from the firewall or monitoring configuration.
