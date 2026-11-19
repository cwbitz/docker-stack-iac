# NetBird

## Metrics transport (observability)
Metrics are **pushed**, not discovered. The central Prometheus runs a remote-write
receiver (`--web.enable-remote-write-receiver`) and publishes it on the host's
NetBird overlay address automatically (it stays on the internal Docker network when
the host has no overlay). Every host's Alloy scrapes its local exporters and
remote-writes them to `http://<central>:9090/api/v1/write`, tagging the series
`source="agent"`. Agents scrape at the central `prometheus_scrape_interval`
(15s), matching what the Grafana datasource declares as `timeInterval`: the
dashboards derive `$__rate_interval` from it, so a series sampled once a minute
(Alloy's own default) yields a single sample per rate window and every `rate()`
panel renders "No data".

There is no peer discovery, no group contract and no scheduled refresh: onboarding
a host is a change in the project that owns it (its Alloy scrape/remote-write
block), never a central target list. Hosts that carry no agent (PVE, storage, the
OpenWrt router) stay in the per-host `file_sd` files under
`.config/prometheus/targets.d/` (`node-*.yml` / `crowdsec-*.yml`, tagged
`source="scrape"`); the central host's own services are scraped statically
(`source="local"`). The three `source` values are what the dashboards use to keep
the central instance first and to separate agent-pushed series from scraped ones.

## Client agent (`roles/infra`, tag `netbird`, Phase 4)
NetBird mesh VPN **client agent** (`netbird` tag, `roles/infra/tasks/netbird_tasks.yml`, `templates/netbird/`): the host joins the NetBird mesh as a peer. Host-network container with `NET_ADMIN`/`SYS_ADMIN`/`SYS_RESOURCE` + `/dev/net/tun`, `netbird_config` volume at `/var/lib/netbird`, **no shared DB** (this is NOT the 4-service self-hosted server). Join credentials are the management server in `.config/netbird/config.yml` (`management_url`; empty = NetBird Cloud) plus the **manual vault secret** `vault_netbird_setup_key` (required to join); both are `| default('')`-guarded so an unfilled vault doesn't break the deploy. The same URL feeds the netbird exporter (empty falls back to NetBird Cloud). It runs as a **router peer** with least-privilege caps (never `privileged`); the container's `/proc/sys` is read-only so it cannot enable forwarding itself, so `netbird_tasks.yml` provisions `net.ipv4.ip_forward=1` on the host via `/etc/sysctl.d/99-netbird.conf` when `netbird_ip_forwarding.v4` is true (default; a routing peer needs it) and `net.ipv6.conf.all.forwarding=1` when `netbird_ip_forwarding.v6` is true (default false) — both set per host under `apps.infra.netbird` in `apps.yml`; a false family is left untouched. The stack carries a `netbird status --check live` healthcheck and a 15s stop grace period (graceful teardown of the host routes/firewall/DNS). **Changing `management_url` needs the persisted profile cleared**: the client stores `ManagementURL` (plus peer identity) in `/var/lib/netbird/default.json`, and the persisted value wins over `NB_MANAGEMENT_URL`, so a URL change alone keeps dialing the old host — use a new setup key for the new management server and reset the `netbird_config` volume (new peer), or `netbird down`/`netbird up --management-url <new>`. Deployed by `roles/infra/` (**Phase 4**, before productivity).

