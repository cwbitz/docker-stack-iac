# Shumoku

`apps.dev.shumoku` (`shumoku` tag, `roles/dev/tasks/shumoku_tasks.yml`,
`roles/dev/templates/shumoku/`) runs the Shumoku Server, which serves the
topology view from NetBox's REST API. It is its own compose project with its own
SQLite volume and is available at `https://shumoku.<domain>` (the subdomain is a
role default, not a per-host knob). It is gated
on both its own `enabled` switch and `apps.dev.netbox.enabled`; disabling either
tears the stack down and keeps `shumoku_data`.

## Architecture

```
NetBox (SSoT, official image)  --REST (read-only token)-->  Shumoku Server
  dcim/ipam/virtualization                                  diagram + dashboards
```

- **NetBox** owns the data: sites, devices, interfaces, cables, VLANs, prefixes,
  VMs and their clusters.
- **Shumoku** reads that data through the bundled `netbox` data-source plugin
  and draws it. It writes nothing to NetBox, so the NetBox reconciler
  (`scripts/netbox_topology.py`) remains the only writer of the declared
  topology.
- Shumoku reads the same REST API that the reconciler writes. NetBox needs no
  plugin and no derived image, so a NetBox upgrade is an image bump only, and
  Shumoku follows its own release cadence. It also models host/guest placement
  from a VM's device or a single-host cluster, which NetBox has no cable for.

Only the NetBox source is configured. Prometheus and Zabbix sources are
intentionally absent.

## Network path, ports and credentials

| Item | Value |
|---|---|
| Image | `ghcr.io/konoe-akitoshi/shumoku:<shumoku_version>` through `image_ref` |
| Container | `shumoku`, listens on `8080`; no host port is published |
| Networks | `ingress_net` (Traefik) + `backend_net` (NetBox API) |
| Route | `Host(shumoku.<domain>)`, `websecure`, `chain-private@file` |
| Volume | `shumoku_data` (SQLite database, named volume) |
| NetBox API | `http://netbox:8080` (internal DNS, both containers on `backend_net`) |
| Administrator | single password, `vault_shumoku_admin_password` |
| NetBox token | `vault_shumoku_netbox_api_token`, provisioned `write_enabled: false` |

The administrator password is rendered to the stack directory as
`shumoku_admin_password` (`0600`, owned by the image's runtime uid/gid `1000`
because Compose mounts a file secret as a bind mount with its host ownership) and
mounted as the Compose secret `/run/secrets/shumoku_admin_password`; the server
hashes it once and never reads it again. The NetBox token is **read-only** (`write_enabled: false`, description
`iac shumoku topology (read-only)`) and is provisioned from the NetBox superuser
on the first run, then stored in the host vault. It is sent only in the Shumoku
API body and ends up in the SQLite data source record; it never appears in the
compose file, a command line or the repository.

TLS terminates at Traefik, so the container runs with
`SHUMOKU_SECURE_COOKIES=true` and `SHUMOKU_TRUST_PROXY=true`. Update checks
follow `apps.dev.shumoku.update_check_enabled` (default `true`; rendered as
`SHUMOKU_UPDATE_CHECK`).

## Provisioning and first login

The role owns the pieces that must be reproducible:

1. generate `vault_shumoku_admin_password` when it is empty;
2. provision the read-only NetBox token when `vault_shumoku_netbox_api_token` is
   empty;
3. deploy the compose project (secret file, compose file, `shumoku_data`);
4. optionally load the per-host configuration at
   `inventory/host_vars/<host>/.config/shumoku/config.yml`: `topology.display`
   converges the topology display settings and `topology.source.options`
   converges the attached NetBox source options (for example `groupDepth:
   location` and custom `roleTypes`), then re-synchronize when the options
   change;
5. log in through the container-local API and make the NetBox data source and
   topology shell converge: create the `netbox` source when absent, update its
   URL/token when they differ, attach it to the `Network` topology with
   `syncMode: on_view`, test the connection, and synchronize once when anything
   changed.

Other content (filters, dashboards, share links, manual layout adjustments) is
stored in `shumoku_data` and managed in the UI; a deploy does not overwrite it.
The `NetBox URL` and token are managed wiring and are restored if edited in the
UI.

Open `https://shumoku.<domain>/`, sign in with the single administrator
password (`make print HOST=<host>` shows the decrypted value), and open
**Topologies → Network**. The NetBox topology is synchronized on view.

## Troubleshooting

- **401 / 403 from NetBox.** The token is missing, revoked or belongs to a
  different NetBox database. Delete `vault_shumoku_netbox_api_token` and re-run
  `make deploy HOST=<host> TAGS=shumoku`; the role provisions a new read-only
  token from `vault_netbox_superuser_password`. If that password was changed in
  the NetBox UI, update the vault first. A token with insufficient object
  permissions is reported by Shumoku per object type and the rest still draws.
- **NetBox returns HTTP 400.** NetBox validates the `Host` header. The role adds
  `netbox` to `ALLOWED_HOSTS` (alongside `netbox.<domain>` and localhost) because
  Shumoku calls `http://netbox:8080`. If a custom NetBox deployment removed it,
  the data-source test reports the 400; restore the entry in
  `roles/dev/templates/netbox/.env.j2` and redeploy the `netbox` tag.
- **NetBox unreachable from the container.** Both containers must be attached to
  `backend_net`; `docker exec shumoku curl -fsS -o /dev/null -w '%{http_code}\n'
  http://netbox:8080/api/status/` proves the path (an unauthenticated `403` is a
  successful reach).
- **Shumoku does not accept the vault password.** After the first start the
  Argon2id hash in `shumoku_data` wins; the bootstrap secret is only read when
  no hash exists. Recover by resetting the administrator password through the
  UI, or recreate the volume only if losing the configured sources is
  acceptable.
- **VMs not drawn with their host.** Shumoku binds a VM to its host when the VM
  names a device or when its cluster has exactly one member device
  (`dcim.Device.cluster`). Set the hypervisor device's `cluster` in the topology
  YAML to the cluster declared for its VMs, as `pve-1` does.
- **Configuration disappeared after a container rebuild.** Sources and
  dashboards live in `shumoku_data`, not in the compose file. A rebuild that
  keeps the volume keeps them; removing the volume loses them and the role
  recreates only the NetBox source and the `Network` shell.

## Rollback

1. Disable the component (`apps.dev.shumoku.enabled: false`) and deploy the
   `shumoku` tag: the compose project is removed, the Traefik router disappears
   with it, and `shumoku_data` is preserved.
2. To remove the stored data as well, delete the named volume
   (`docker volume rm shumoku_data`) after step 1, and remove
   `vault_shumoku_admin_password` / `vault_shumoku_netbox_api_token` from the
   host vault if the credentials should not be reused.
3. NetBox is untouched by the rollback; it keeps the official image and its data.
