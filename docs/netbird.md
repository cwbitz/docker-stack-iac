# NetBird

## Peer discovery (observability)
The central observability stack discovers the mesh peers to scrape from the **NetBird
management API** — the running service's public interface, NOT the sibling
`netbird-iac` project's config. It never reads that project's vars/vault:

- Inputs: the management API URL is the per-host `netbird_management_url`
  (`host_vars/<host>/main.yml`; full URL with scheme, no trailing slash, e.g.
  `https://netbird.example.com`), plus this project's vault
  `vault_netbird_service_admin_access_token`
  (a service-user PAT) for Prometheus discovery, and
  `vault_netbird_setup_key` for this host's own netbird agent. The agent is owned
  here because **this project owns the host** (agent ownership = host ownership).
- Discovery filters peers by the documented **contract groups**
  (`netbird_discovery_groups`, default `[endpoint, home-router]`; `endpoint` =
  observed clients, `home-router` = routed gateways) and reads each peer's `ip`
  (or `dns_label` via `netbird_discovery_target`) from `GET /api/peers`.
- The scrape target is always the peer's **NetBird FQDN** (`dns_label` from the
  API), resolved via the NetBird embedded DNS through a Prometheus `dns:`
  override (the host's own overlay IP) — no overlay IP is baked into any target.
  The discovery host itself is excluded (it is scraped by the local jobs).
- The only cross-project interface is therefore: the NetBird **API/DNS**, the
  **contract group names**, and **credentials** — no shared config files.

**Refreshing it is a snapshot, not a watcher**: the discovery runs during the
observability deploy and writes `prometheus/targets.d/{netbird-peers,crowdsec-netbird}.yml`.
Prometheus file_sd re-reads those files (5m), but they only change when discovery
runs again — so a peer enrolled later needs `make discovery`
(`playbooks/netbird-discovery.yml`), which re-queries the API and re-renders just
those two files: no config rendering, no container restarts. Schedule it (cron /
systemd timer on the control node) for hands-off onboarding.

## Client agent (`roles/infra`, tag `netbird`, Phase 4)
NetBird mesh VPN **client agent** (`netbird` tag, `roles/infra/tasks/netbird_tasks.yml`, `templates/netbird/`): the host joins the NetBird mesh as a peer. Host-network container with `NET_ADMIN`/`SYS_ADMIN`/`SYS_RESOURCE` + `/dev/net/tun`, `netbird_config` volume at `/var/lib/netbird`, **no shared DB** (this is NOT the 4-service self-hosted server). Join credentials are the per-host `netbird_management_url` (`host_vars/<host>/main.yml`; empty = NetBird Cloud) plus the **manual vault secret** `vault_netbird_setup_key` (required to join); both are `| default('')`-guarded so an unfilled vault doesn't break the deploy. It runs as a **router peer** with least-privilege caps (never `privileged`); the container's `/proc/sys` is read-only so it cannot enable forwarding itself, so `netbird_tasks.yml` provisions `net.ipv4.ip_forward=1` on the host via `/etc/sysctl.d/99-netbird.conf` when `netbird_ip_forwarding.v4` is true (default; a routing peer needs it) and `net.ipv6.conf.all.forwarding=1` when `netbird_ip_forwarding.v6` is true (default false) — both in `host_vars/<hostname>/main.yml`; a false family is left untouched. The stack carries a `netbird status --check live` healthcheck and a 15s stop grace period (graceful teardown of the host routes/firewall/DNS). **Changing `netbird_management_url` needs the persisted profile cleared**: the client stores `ManagementURL` (plus peer identity) in `/var/lib/netbird/default.json`, and the persisted value wins over `NB_MANAGEMENT_URL`, so a URL change alone keeps dialing the old host — use a new setup key for the new management server and reset the `netbird_config` volume (new peer), or `netbird down`/`netbird up --management-url <new>`. Deployed by `roles/infra/` (**Phase 4**, before productivity).

