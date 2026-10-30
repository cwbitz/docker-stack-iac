# observability

`roles/observability/` observability stack (`observability` tag; `main.yml` includes `tasks/observability_tasks.yml`, templates under `templates/observability/`; gated on `observability_enabled`, true while any service is enabled). Deployed in Phase 4 after `infra`; it consumes the mandatory `socket_proxy`/`traefik`/`crowdsec` containers and nothing depends on it back. Runs require role context (drive it via the playbook). Single compose project `observability` with Grafana, Prometheus, Loki, Tempo, Pyroscope + Alloy. Every service is independently toggleable via `containers.observability.<service>.enabled` (no dependency graph); consumers degrade gracefully — Grafana provisions a datasource only for an enabled backend, Prometheus only scrapes enabled targets, and Alloy only emits to enabled Loki/Tempo. The compose project is torn down only when every service is disabled. Grafana route is `chain-private@file` (allowlist + CrowdSec) with **app-level Authentik OAuth2** (`GF_AUTH_GENERIC_OAUTH_*`) reading client id/secret from `vault.yml` — no forward-auth needed. `prometheus.`/`pyroscope.` routes are `chain-private@file`; Tempo and Loki have no UI so they are not exposed (Grafana datasources only).  Loki is published on `loki_publish_addr` (`auto` = the host's current NetBird overlay address, resolved at deploy time, so a re-enrolled peer cannot leave a stale bind address; a published port needs `ingress_net`). Alloy additionally runs a **syslog receiver** (`alloy_syslog_publish`, RFC3164) for devices that cannot run Alloy — OpenWrt routers forward their logd to it (`openwrt-iac`, tag `monitoring`). Prometheus scrapes directly: `traefik:9100` (metrics entrypoint), `crowdsec:6060` (enabled via `config.yaml.local` override), `alloy:12345` (only when alloy is enabled). Host OS metrics come from a node_exporter deployed by **`roles/monitoring`** (`monitoring_enabled`; Debian package + systemd unit, listen address pinned to the host's LAN address `ansible_host:9100` — the central Prometheus runs on this host, so no overlay address and no boot-wait is involved) or, if that knob is off, left to the **host supply layer** (e.g. cloud-init). `node_exporter_collectors` lists the collector toggles the role enables on top of the package defaults (defaults: buddyinfo, cgroups, drm, ethtool, interrupts, ksmd, lnstat, logind, mountstats, perf, processes, qdisc, softirqs, sysctl, tcpstat, wifi, xfrm, zoneinfo — every toggle whose collector reports success as the `prometheus` user, which is what fills the interrupts, process and TCP-socket panels); collector flags already present in `/etc/default/prometheus-node-exporter` are replaced by this list, other flags are preserved. `observability_tasks.yml` probes `<ansible_host>:9100` — the very address the rendered scrape target uses — and only adds the local scrape target (`job="node-exporter"` / `instance=<hostname>`, the host's own name, matching the NetBird peer name and the log `host` label) when it answers, so an absent exporter never shows as a permanently down target. Extra node_exporters on other nodes are scraped by Prometheus **file_sd** from the rendered `prometheus/targets.d/*.yml` (driven by `prometheus_extra_node_exporters_endpoint`, a list of `{target, instance}`), so adding a node needs no template change. Every job scrapes at `prometheus_scrape_interval` (15s), which the Grafana Prometheus datasource declares as `timeInterval`; agent-pushed series must arrive at the same cadence, because Grafana derives `$__rate_interval` from that interval and a slower stream leaves the `rate()` panels empty. `make check-cadence` measures the real cadence per instance from Prometheus (`count_over_time(up[5m])`) and fails when one is slower than twice the declared interval (the point where a rate window holds a single sample). Alloy collects docker logs via `DOCKER_HOST=tcp://socket_proxy:2375` + host `/var/log` (ro) → Loki, forwards OTLP traces → Tempo, and (when Pyroscope and Alloy are both enabled) scrapes the stack's own Go services' pprof endpoints and remote-writes them to Pyroscope (`pyroscope.scrape` → `pyroscope.write`), so the host profiles its central stack out of the box; applications on other nodes push profiles directly to `pyroscope:4040` over the overlay instead. When `containers.observability.nvidia_gpu_exporter.enabled` is on AND `hwaccel_enabled` is on AND `gpu_detect` resolves an NVIDIA backend, the stack also runs `utkuozdemir/nvidia_gpu_exporter` (GPU metrics, `:9835`, NVIDIA device reservation), scraped by the `nvidia-gpu-exporter` job. `containers.observability.nvidia_gpu_exporter.backend` selects how it reads the driver: `exec` (default) runs `nvidia-smi`, `nvml` pulls the `-nvml` image variant from GHCR, reads the driver library directly and adds XID errors, the energy counter, PCIe throughput and MIG instances. Conversely, when `containers.observability.amd_gpu_exporter.enabled` and `gpu_detect` resolves an AMD backend, it runs `rocm/device-metrics-exporter` (GPU metrics, `:5000`, `/dev/kfd` + `/dev/dri` + `/sys`), scraped by the `amd-gpu-exporter` job. Each exporter is included only for its detected backend, so a host runs at most one.


## Alerting

Alert rules, contact points and notification policies are provisioned as files
from `templates/observability/grafana/alerting/` (`rules.yml.j2`,
`contact-points.yml.j2`, `notification-policies.yml.j2`); when the rendered rule
set changes the role restarts Grafana so the files are re-read. The rules cover
target health, disk and inode capacity (usage and growth prediction),
CPU/memory/load, clock drift, TLS expiry, ZFS pool state, OOM kills, Traefik 5xx
bursts, CrowdSec bans, NetBird peer presence, GPU temperature, the container
metrics from cAdvisor (restart, memory limit, critical container missing) and
the age of the last completed borg-ui run.

Container-level metrics come from the privileged `cadvisor` container
(`containers.observability.cadvisor.enabled`, image pinned by `cadvisor_version`,
scraped by the `cadvisor` job); its three rules read `container_*` series, so a
stopped container shows up as a gap rather than a silence.

Delivery goes through ntfy: `ntfy-critical` (`priority=5`), `ntfy-warning`
(`priority=3`) and `ntfy-heartbeat` (`priority=1`, no sound), selected by the
`severity` label, and a recovered alert still sends its resolved message.
Grafana posts its raw webhook JSON, so the readable message is rendered on the
ntfy side by the `grafana` template, overridden by
`roles/productivity/templates/ntfy/grafana.yml.j2` and mounted read-only at
`/etc/ntfy/templates`: the title is a status/severity emoji plus the alert name,
the Markdown body is one line per alert (its `summary`, plus the instance when
the summary does not name it), and tapping the notification opens the Grafana
alert list. Without that file ntfy falls back to its built-in `grafana`
template, so alerts still arrive.

`Watchdog` is the pipeline heartbeat only, so it is routed to
`ntfy-heartbeat` with a weekly repeat instead of the normal interval. While
`ntfy_enabled` is off no contact point or policy is provisioned, and Grafana's
built-in `empty` contact point is deleted so an unrouted alert cannot vanish.

A timer (`grafana-contact-point-test.service`, scheduled by
`grafana_contact_point_test_on_calendar`, default `*-*-* 10:00:00`) exercises the
`ntfy-warning` receiver through Grafana's notification test API, so a broken
contact point surfaces as a failed unit instead of a silent gap.
An empty `grafana_contact_point_test_on_calendar` stops the timer and removes
its units and script, so `""` is the way to turn the self-test off.

## Grafana dashboards

Seven dashboards, all switched by `grafana_dashboards_default` /
`grafana_dashboards_overrides`: `node-exporter`, `zfs`, `gpu` (title "GPU"), `netbird` (title "NetBird"), `remnawave`, `crowdsec` (title "CrowdSec"), `traefik` (the 25330 layout). The sources live in
`roles/observability/templates/observability/grafana/dashboards/` as `.json.j2`
templates (`{% raw %}` keeps Grafana's `{{ ... }}` variables intact), and
`scripts/check_dashboards.py` renders every one of them in `make lint` to catch
broken JSON, duplicate uids, a missing `editable: false` or an unpinned
datasource.

`node-exporter` is grafana.com 25839 (Node Exporter Full v2) imported in full and
wired to this fleet's labels (`job=node-exporter`, `instance=<hostname>`), one
host per view; the InfiniBand section is removed (no IB fabric here) and the
CPU/RAM/SWAP/RootFS/Uptime stats are enlarged.

`gpu` is grafana.com 25547 wired to the NVIDIA exporter: one row per
physical GPU (utilization, encoder, NVENC sessions, VRAM, temperature, power,
P-state, throttling, health). The per-GPU detail dashboard is not shipped.

`zfs` is grafana.com 24987 (ZFS / Overview) for the pool-owning hosts: pool state
(green background when online, red when offline), dataset space, workload, disk
latency, the SMART row and the full ARC breakdown (lists, L2ARC, prefetch,
size/headroom/contents), plus a Capacity row with per-pool used/free/size from the
`zfs_exporter`. The Host list offers only hosts that report a pool, so a node
whose disks are passed through elsewhere never shows up. The SMART row is fed by
the `smartctl` textfile collector that the storage host's cloud-init installs
(`/usr/local/sbin/smartctl-textfile` + a 5-minute timer writing
`smartctl_device_*` into the node_exporter textfile directory).

`netbird` (title "NetBird") is the Tailscale/Headscale mixin rebuilt on the
`netbird-api` exporter (management API), combining grafana.com 24178 (Tailscale /
Machine) and 24516 (Headscale / Overview) into one view without repeating a
metric: the fleet summary (machines, users, setup keys, route state, exporter
scrape status), the machine tables (including the machines that are offline),
the connection-state trend, users, the setup keys with their lifecycle, and a
`Machine` drilldown (connection state and time since last check-in). NetBird
exposes no dataplane counters (path split, bytes/packets, dropped packets, health
messages, services) and no API-key or database-health metric, so those panels are
absent rather than empty. Every series is aggregated to the peer before display
(`max by (peer_name)`), because `netbird_peer_connection_status_by_name` carries
`connected` as a label and would otherwise plot one machine twice.

`remnawave` is grafana.com 25576 and reads the panel's authenticated `/metrics`
endpoint on `remnawave:3001`, scraped with `basic_auth` from a `password_file`
rendered from the vault.

`traefik` is grafana.com 25330 (Kubernetes Traefik Ingress NextGen) with the
Kubernetes-only `pod` selector removed. Router metrics are enabled in the Traefik
static config (`addRoutersLabels`); a router/service series appears only after
that router has served its first request since Traefik started, which is why the
Router selector lists the routers that saw traffic.

`crowdsec` is grafana.com 21419 with the panels re-based on the metrics this
fleet exposes: Overview (version, uptime, lines read/parsed/whitelisted, stored
alerts, active decisions, machines), Acquisition, AppSec, Local API, Parsers,
Scenarios, Whitelists and System, plus `Top 10 Scenarios (alerts)`. Alerts come
from `cs_alerts` (stored alerts by scenario, the figure `cscli alerts list` and
the CrowdSec web UI report), never from the bucket counters: CrowdSec publishes
`cs_bucket_*` only while buckets exist, so those series vanish on an idle
instance and their range increases cannot be compared with the UI. The Scenarios
row keeps the bucket view for the same reason it is empty on a quiet instance.
Lines read/processed sum the whole `cs_*source_hits_total` family, so a new
acquisition source needs no dashboard change. Every query is pinned to
`instance="$instance"`; the `process_*` panels also pin `job=~"crowdsec.*"`
because every scrape job on this host shares `instance=<hostname>`, so an unpinned
`process_start_time_seconds` would sum every exporter. The AppSec row stays empty
until an AppSec engine is enabled; that engine is what `cs_appsec_*` reports.
