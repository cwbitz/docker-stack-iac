# observability

`roles/observability/` observability stack (`observability` tag; `main.yml` includes `tasks/observability_tasks.yml`, templates under `templates/observability/`; gated on `observability_enable`, derived from the stack service toggles in `roles/observability/defaults/main.yml` — cAdvisor is not included in that enabling expression, so a host with only `cadvisor` enabled is treated as disabled). Deployed in Phase 4 after `infra`; it consumes the mandatory `socket_proxy`/`traefik`/`crowdsec` containers and nothing depends on it back. Runs require role context (drive it via the playbook). Single compose project `observability` with Grafana, Prometheus, Loki, Tempo, Pyroscope + Alloy. Every service is independently toggleable via `apps.observability.<service>.enable` (no dependency graph); the role renders each container's startup minimum and the operator owns the rest of its configuration under `.config/<app>/` (see *Per-host configuration* below), so what is scraped and what Alloy collects is declared in the host's own files. The compose project is torn down only when every service is disabled. Grafana route is `chain-private@file` (allowlist + CrowdSec) with **app-level Authentik OAuth2** (`GF_AUTH_GENERIC_OAUTH_*`) reading client id/secret from `vault.yml` — no forward-auth needed. `prometheus.`/`pyroscope.` routes are `chain-sso@file`; Tempo and Loki have no UI so they are not exposed (Grafana datasources only).  Loki, Prometheus and Alloy's syslog/OTLP receivers are published on `loki_publish_addr` / `prometheus_publish_addr` / `alloy.syslog_publish` / `alloy.otlp_publish`: `auto` binds `0.0.0.0` (every interface — the overlay included — so a re-enrolled NetBird peer or a changed overlay address can never leave a stale bind), a literal address pins the bind, and an empty value publishes no port (a published port needs `ingress_net`). Alloy additionally runs a **syslog receiver** (`alloy_syslog_publish`, RFC3164) for devices that cannot run Alloy — OpenWrt routers forward their logd to it (`openwrt-iac`, tag `monitoring`). The same timeline carries the IDS layer: the `suricata` slice ships EVE JSON with
`suricata.forward` into the single collector its `url` names (`format: loki` for
this Loki, `format: ndjson` for the OpenSearch shipper below), so an alert, the DNS
query that preceded it (dnsmasq/honk via logd) and a CrowdSec decision are
three streams under one `host` label and one time axis. Prometheus scrapes directly: `traefik:9100` (metrics entrypoint), `crowdsec:6060` (enabled via `config.yaml.local` override), `alloy:12345` (only when alloy is enabled). The NetBird API exporter is sampled on its own cadence in the operator's job definition (the committed reference uses a 120s interval and 90s timeout): that exporter refetches all nine management-API endpoints on every scrape with no cache and no timeout knob, and that API answers in 1-3 s, so the default 15s/10s pair reads ordinary API latency as a flapping target. Its scrape job is `netbird-exporter`; the API itself is probed separately (see *Probes* below). Host OS metrics come from a node_exporter deployed by **`roles/monitoring`** (`monitoring.enable`; Debian package + systemd unit, listen address pinned to `monitoring.node_exporter.listen_address` (empty = the host's LAN `ansible_host`) on `monitoring.node_exporter.port` (default 9100) — the central Prometheus runs on this host, so no overlay address and no boot-wait is involved) or, if that knob is off, left to the **host supply layer** (e.g. cloud-init). `monitoring.node_exporter.collectors` lists the collector toggles the role enables on top of the package defaults (defaults: buddyinfo, cgroups, drm, ethtool, interrupts, ksmd, lnstat, logind, mountstats, perf, processes, qdisc, softirqs, sysctl, tcpstat, wifi, xfrm, zoneinfo — every toggle whose collector reports success as the `prometheus` user, which is what fills the interrupts, process and TCP-socket panels); collector flags already present in `/etc/default/prometheus-node-exporter` are replaced by this list, other flags are preserved, and `monitoring.node_exporter.extra_args` appends additional node_exporter CLI flags. Prometheus pulls `/metrics` from that address; overriding the listen address or port requires matching the operator `node-exporter` scrape target in `.config/prometheus/prometheus.yml`. The node-exporter scrape job (`job="node-exporter"` / `instance=<hostname>`, the host's own name matching the NetBird peer name and the log `host` label) is operator config in `.config/prometheus/prometheus.yml`; the role does not probe or auto-add a target. That file is rendered as a Jinja template (so the blackbox probe labels can use `{{ domain_name }}` instead of a literal domain), while `.config/prometheus/rules/*.yml` and `targets.d/*.yml` are copied verbatim. Extra node_exporters on other nodes are scraped by Prometheus **file_sd** from the per-host `targets.d/node-*.yml` files under `.config/prometheus/`, so adding a node needs no template change. Every job scrapes at `prometheus_scrape_interval` (15s), which the Grafana Prometheus datasource declares as `timeInterval`; agent-pushed series must arrive at the same cadence, because Grafana derives `$__rate_interval` from that interval and a slower stream leaves the `rate()` panels empty. `scripts/apps/check-cadence.sh` measures the real cadence per instance from Prometheus (`count_over_time(up[5m])`) and fails when one is slower than twice the declared interval (the point where a rate window holds a single sample). Alloy collects docker logs via `DOCKER_HOST=tcp://socket_proxy:2375` + host `/var/log` (ro) → Loki, forwards OTLP traces → Tempo, and (when Pyroscope and Alloy are both enabled) scrapes the stack's own Go services' pprof endpoints and remote-writes them to Pyroscope (`pyroscope.scrape` → `pyroscope.write`), so the host profiles its central stack out of the box; applications on other nodes push profiles directly to `pyroscope:4040` over the overlay instead. When `apps.observability.nvidia_gpu_exporter.enable` is on AND `hwaccel_enable` is on AND `gpu_detect` resolves an NVIDIA backend, the stack also runs `utkuozdemir/nvidia_gpu_exporter` (GPU metrics, `:9835`, NVIDIA device reservation), scraped by the `nvidia-gpu-exporter` job. `apps.observability.nvidia_gpu_exporter.backend` selects how it reads the driver: `exec` (default) runs `nvidia-smi`, `nvml` reads the driver library directly and adds XID errors, the energy counter, PCIe throughput and MIG instances (one image serves both backends). Conversely, when `apps.observability.amd_gpu_exporter.enable` and `gpu_detect` resolves an AMD backend, it runs `rocm/device-metrics-exporter` (GPU metrics, `:5000`, `/dev/kfd` + `/dev/dri` + `/sys`), scraped by the `amd-gpu-exporter` job. Each exporter is included only for its detected backend, so a host runs at most one.


`Disk predicted full` extrapolates the last six hours of
`node_filesystem_avail_bytes` 24h forward, but only fires while the filesystem is
**also under 20% free**: a prediction alone follows every write burst, so a build
or a backup staging tens of gigabytes on a half-empty disk used to read as "fills
within 24h" (measured: 65% free, prediction swept to −94 GB). Free-space and
inode ratios stay the always-on capacity alarms; the prediction adds lead time
for a disk that is genuinely running out.

A host whose usage genuinely swings (a build host staging tens of gigabytes at a
time) gets its own instance-pinned capacity rule at a stricter threshold (85%
instead of 90%), and the generic rule excludes that instance so one host never
carries two overlapping disk alerts. The pin lives in the per-host rules file, so
adding another host with a different budget is a copy of that rule with its
`instance` label and threshold.

## OpenSearch / IDS log stack

A second compose project in the same role: `opensearch_tasks.yml` (templates under `templates/opensearch/`, assets under `files/opensearch/`). It is independent of `observability_enable` — its own project, its own teardown — and is removed by `teardown_compose_stack` when the host disables it. Three independently switchable containers, each its own `apps.observability.*` entry:

| Entry | Container / service | Role |
|---|---|---|
| `opensearch` | `opensearch` | Single-node cluster (security plugin off, `backend_net` only) that stores the daily `suricata-<date>` index; `heap_size` sets the JVM heap and `mem_limit` caps the container. |
| `opensearch_dashboards` | `opensearch-dashboards` | OpenSearch Dashboards at `osd.<domain>` behind `chain-private@file` + `auth-authentik@file`; its Authentik forward-auth application rides `opensearch_dashboards_enable`, so disabling the container also removes its route and SSO application. `refresh_interval_seconds` sets the provisioned dashboard's auto-refresh interval (default `300`, minimum `5`). |
| `fluent_bit` | `fluent-bit` | The Fluent Bit receiver: NDJSON over HTTP on `opensearch.<domain>` and RFC3164 syslog on UDP 5515, Lua-normalised and GeoIP-enriched from the DB-IP database, one document per Suricata EVE record and one `suricata-*` index per day. `mem_limit` caps it. |

`opensearch_dashboards` and `fluent_bit` require `opensearch.enable` (no cluster, no clients); both default to `true`. The cluster itself defaults to `false` because the stack is heavy. The stack directory, the containers and the volume live under the `opensearch` names.

**Memory sizing.** `heap_size` (default `1g`) is the JVM `-Xms`/`-Xmx`; the process keeps roughly another 1 GiB of anonymous memory off-heap (metaspace, code cache, Netty direct buffers and the plugin thread stacks, which scale with the host's core count). `mem_limit` (default `3g`) has to cover the heap *plus* that off-heap footprint plus reclaim headroom: a cap sized close to the heap alone leaves the container pinned at its ceiling and trips the `infra-container-memory` alert even though the heap itself has spare room. Raise `mem_limit` together with `heap_size`, and keep the heap at or below 31g (the JVM cannot use a larger compressed-oops heap).

**Single-node replicas.** One node cannot allocate a replica, so every index is kept at `number_of_replicas: 0`: the catch-all `single-node` index template (priority 0) covers new indices, the `ids` template pins it for the daily `suricata-*` index, and a settings pass over the existing indices clears anything a plugin created with the default. Without it the cluster reports `yellow` on every plugin system index and on the newest daily index, which hides a genuinely unassigned primary shard.

`fluent-bit.yaml` and `fluent-bit.lua` are converged through `seed_config` and only restart the `fluent-bit` container when their content changes; the stack itself deploys through `deploy_compose_stack`, so a rerun with no change is a no-op. The syslog input parses RFC3164, extracts and parses the JSON EVE payload, and the Lua script normalises Suricata EVE records, maps `src_ip`/`dest_ip` to the GeoIP lookup keys, translates the flat DB-IP fields (`country_code`, `latitude`, `longitude`) into the dashboard's `*_geo_*` fields, sets `eve_time` and emits `job`; one `rewrite_tag` filter then routes to the Suricata OpenSearch output. The GeoIP database (DB-IP city MMDB) is downloaded once into `opensearch_geoip_dir` and size-checked before the receiver starts.

`files/opensearch/provision_ids_dashboard.py` holds the shared builders (index template, index pattern, visualizations, dashboard, saved search, monitors and detector). `files/opensearch/provision_suricata.py` sets the Suricata index pattern, field catalog and saved-object ids and provisions the `suricata-*` dashboard, visualizations, raw search, the rate-spike monitor, the anomaly monitor and one detector. The Suricata detector keeps writing to the shared AD result index, which the Grafana read-only panel queries. Every write compares against the stored object first and only POSTs/PUTs when it differs, then prints `SUMMARY changed=N`; the task maps a non-zero total to `changed`, so a converged run reports `changed=0`. Monitors are updated in place (`PUT`) instead of deleted and recreated, so their state survives a deploy, and the ntfy destination is looked up in the Notifications plugin before creating one.

Both geo maps are Vega visualizations over `suricata-*` (a `geotile_grid` aggregation with a `geo_centroid` sub-aggregation), not `map` saved objects: the Vega map engine keeps scroll-wheel zoom (`config.kibana.scrollWheelZoom`), draws the per-point counts and highlights a point on hover, none of which the MapLibre map plugin offers together. **The basemap is a bundled country atlas, not a tile service.** `mapStyle: false` disables Dashboards' own basemap, and `files/opensearch/world-countries.geojson` (Natural Earth 1:50m admin-0 borders, public domain, simplified with a topology-preserving pass, keyed by ISO 3166-1 alpha-2) is drawn as `shape` marks through the map projection with white 0.5 px borders (the CrowdSec `borderColor`/`borderWidth`). Countries shade on the CrowdSec four-step red scale (`quantize` over the alert count in that country from a `terms` aggregation on `src_geo_country` / `dest_geo_country`, joined onto the atlas with a `lookup`; alerts without a country land in an `UNKNOWN` bucket that widens the domain exactly as CrowdSec's `UNKNOWN` id does, so the busiest *country* is not forced onto the darkest step), hovering a country darkens only that country to 85% of its fill (the CrowdSec web UI's `filter: brightness(0.85)`, reproduced as a second, darkened quantize scale plus a darkened land tone; the rest of the map is untouched), and each grid point is the CrowdSec marker: a 2.5 px `#dc2626` dot with a white hairline and a staggered dark-red/white pulse ring on a Vega `timer` signal. The per-point count is not drawn on the map; it lives in the hover tooltip. That reproduces the CrowdSec web UI world map (its map is a local Natural Earth atlas rendered with `@nivo/geo`/`d3-geo`, plus pulsing attack markers) instead of depending on a basemap the browser must reach. The alternative — Dashboards' default OpenSearch maps layer — resolves its tile URL from `maps.opensearch.org`, which is unreachable in a LAN-only deployment; when that lookup fails the map view passes an undefined tile URL to Leaflet, whose `Util.template` throws `Cannot read properties of undefined (reading 'replace')` and the whole panel shows an error instead of drawing. A bundled atlas renders identically on every host, needs no egress and no tile attribution. The severity/priority panels are one stacked timeline per profile, so an absent value does not leave an empty panel behind. The bar charts (country counts, the severity/priority timeline and the source-IP timeline) are Vega too, with a hover signal that highlights the hovered bar or segment; the legacy histogram only highlights a whole series.

**Auto-refresh versus panel state.** The Suricata dashboard opens on the last 7 days (`timeFrom: now-7d`) and auto-refreshes every `apps.observability.opensearch_dashboards.refresh_interval_seconds` (default `300`, minimum `5`). A refresh re-runs each panel's query and re-renders it, so transient UI state returns to the panel default: an expanded event row collapses, a panned or zoomed map goes back to the spec's `config.kibana` viewport, table pagination resets. OpenSearch Dashboards has no setting that preserves that state across a refresh, so inspection work belongs in a window that outlives it — `View single document` / `View surrounding documents` for one event, a filter for one region — and the interval is the only lever the role owns.

**Why the OSD profile is API-provisioned.** Grafana reads its `provisioning/` directory on startup; OpenSearch Dashboards does not. Dashboards, visualizations, index patterns and saved searches are saved objects stored in OpenSearch and can only be written through the saved-objects API (the file-based path is an `.ndjson` export/import that still needs an API call). Keeping the builder also keeps the index pattern's field catalog refreshed from the live mapping; an `.ndjson` snapshot freezes that catalog until it is re-exported. Alerting monitors and anomaly detectors are plugin APIs rather than saved objects, so they need an API loader either way.

**Direct ingest was evaluated.** A Fluent Bit `opensearch` output plus an ingest pipeline (GeoIP, `job`, `alert_time`) reproduced the schema on the same alert, so the data plane is viable. It was not chosen: the OpenSearch GeoIP processor's bundled GeoLite2 database put `203.0.113.10` in Hangzhou while DB-IP and `ip-api` put it in Beijing, the date processor truncated the sub-second `seconds` value, and pointing `opensearch.<domain>` at the cluster would expose the bulk/index write-and-delete API to every `chain-private` client. The receiver instead stays a write-only HTTP app: Fluent Bit with the `lua` and `geoip2` filters, using the same DB-IP database, behind the same Traefik route.

**Wiring the sensor.** The index patterns, templates and dashboards are provisioned before any event exists, so a fresh stack renders empty dashboards (zero counters, empty maps). OpenSearch Dashboards refreshes a pattern's fields from the live mapping on load; with no matching index it reports `No matching indices found` and cannot fetch them, so each pattern also stores its dashboard's field catalog (the same fields the index template declares) and the panels keep resolving their field names. That empty state ends when the sensor reaches the receiver: OPNsense forwards Suricata EVE syslog to Fluent Bit UDP 5515 through a dedicated syslog destination (and still forwards general router syslog to Alloy for Loki); other sensors may post NDJSON to `https://opensearch.<domain>/` through `suricata.forward`. The receiver's Lua filter routes records carrying `event_type` to `suricata-*`, and the first event brings the matching dashboard online.

**Metrics vs alerts.** OSD owns the alert documents and its alerting/anomaly-detection plugins: Suricata owns the active index pattern, the rate-spike and anomaly monitors and the detector. Keep native OPNsense Suricata/Monit for sensor health and local immediate alerts (ruleset/daemon failures); use OSD monitors for aggregate rate-spike and anomaly alerts across the indexed EVE stream, and Grafana/Prometheus for metrics. OSD monitors can only query OpenSearch indices, so metrics stay in Prometheus; OSD does not duplicate the scrape. Per-host Grafana content is limited to active-service dashboards and the `infra` alert-rule group (`infra-*`), covering scrape targets, hosts, containers, probes and the rest of the deployed stack.

Grafana also carries an `OpenSearch` datasource (the bundled Elasticsearch datasource against `http://opensearch:9200`); it is read-only and OSD remains the authoring UI.

**Notification topics.** Each alert source owns its channel: Grafana's topic is the literal value in `.config/grafana/alerting/contact-points.yml`; the OpenSearch monitors read `ntfy_topic_suricata` from `.config/opensearch/alerting.yml` (default `suricata_alerts`). The role exposes no `apps` knob for these; subscribe to the streams you want on the client.


## Per-host configuration (required minimum + user fragments)
Every component that reads a configuration file follows one model: the role
renders **only what the container needs to start and to stay wired into this
stack** (the ports other containers and Grafana datasources address, the storage
paths inside the mounted volumes, the schema Loki cannot start without, the OTLP
receivers Alloy forwards to, Alloy's own collection pipelines). Everything an
operator tunes is a **fragment under the per-host `.config/<app>/` directory**,
merged over the base in filename order (mapping keys override, lists are appended
without duplicates). After the merge the role asserts the wiring, so a fragment
cannot silently point another component at nothing.

The role is deployed as one unit: drive it with `TAGS=observability` (its tasks share
that single tag, so `TAGS=tempo`/`TAGS=loki` select nothing).

| Component | Role-rendered minimum (official example) | Operator content in `.config/<app>/` |
|---|---|---|
| Prometheus | `global` (the declared scrape/evaluation cadence the dashboards derive `$__rate_interval` from) | `*.yml` merged over it: every `scrape_configs` job, `rule_files`, `targets.d/*.yml` files, `rules/*.yml` |
| Loki | `auth_enable`, the HTTP port, filesystem storage under `/loki`, the tsdb/v13 schema | `*.yml` merged: retention, limits, compactor |
| Tempo | the HTTP port, the OTLP receivers, local trace storage | `*.yml` merged: metrics generator, overrides, reporting |
| Pyroscope | the HTTP port, the data directory | `*.yml` merged: limits, retention |
| Alloy | an empty configuration (the directory just has to exist) | `*.alloy` files: every pipeline (docker/journal logs, Traefik log, syslog receiver, OTLP into Tempo, self-scrape into Pyroscope) |

The role no longer renders a job, a limit or a pipeline conditionally on which
containers are enabled: the minimum always starts the container, and everything
the stack's dashboards read has to be declared by the operator. A host that
enables a container without configuring it gets that container running and no
data in the panels - the deploy does not invent the wiring.

A host with no fragments still runs; it just collects and scrapes nothing. The committed reference fragments under
`inventory/host_vars/example/.config/` are the starting point for a new host, and
`make prep` copies them with the rest of the example host directory.

Scrape targets, retention and limits are therefore **not** `apps.yml` knobs any
more: `apps.observability.prometheus.extra_*_exporters`/`extra_crowdsec_targets`,
`apps.observability.loki.retention` and `apps.observability.pyroscope.retention`
were removed in favour of the files above. Knobs that describe the *container*
rather than its configuration file stay in `apps.yml`: `enabled`, `mem_limit`,
the publish addresses (`prometheus.publish_addr`, `loki.publish_addr`,
`alloy.syslog_publish`,
`alloy.otlp_publish`) and Prometheus' retention and Go memory-limit ratio
(`prometheus.retention`, `prometheus.retention_size`, `prometheus.gomemlimit_ratio`),
which are container command-line arguments rather than configuration-file content.

## Alerting

Alert rules are per-host files: `inventory/host_vars/<hostname>/.config/grafana/alerting/rules.yml`
(copied to `grafana/provisioning/alerting/rules.yml`; the committed reference set
lives in `inventory/host_vars/example/.config/grafana/alerting/rules.yml`). Contact
points and notification policies are per-host files too
(`inventory/host_vars/<hostname>/.config/grafana/alerting/contact-points.yml`,
`.../notification-policies.yml`): the role copies these files whenever
`application.grafana_file_provisioning_enable` is true; only the deletion of the built-in
`empty` contact point is gated on `ntfy_enable` (the copied files are not removed
when ntfy is disabled). When the
rule file changes the role restarts Grafana so it is re-read. The rules cover
target health, disk and inode capacity (usage and growth prediction),
CPU/memory/load, clock drift, TLS expiry, ZFS pool state, OOM kills, Traefik 5xx
bursts, CrowdSec bans, NetBird peer presence, GPU temperature, the container
metrics from cAdvisor (restart, memory limit, critical container missing) and
the age of the last completed borg-ui run.

**Probes.** `blackbox-exporter` (`apps.observability.blackbox_exporter`) is a
multi-target prober: Prometheus scrapes `/probe?target=…&module=…` and the result
is a synthetic measurement of the path a client takes, not of a process. A probe
job's own `up` only says the prober answered, so a probe is judged by
`probe_success` and the reference set watches it (`Probe failing`) next to `up`
(`Target down`).

A dependency-backed exporter (one that builds its `/metrics` from a live upstream
API call) reports `up=0` when that upstream is unreachable, which `Target down`
would page as a dead host. Such a job is excluded from `Target down`, carries its
own `Exporter cannot scrape its upstream` rule (warning, 15m) and leaves the
upstream outage to the probe of that upstream; `netbird-exporter` is the
reference case (its upstream is the `netbird-api` probe).

Two kinds of target are probed:

- `netbird-api` calls the management API over the edge's public name, expecting
  the unauthenticated **401** with TLS verified — a 401 proves the router, the
  certificate and the API are serving, without a credential in the scrape config.
- `probe-grafana`, `probe-traefik` and `probe-prometheus` cover the UI vhosts.
  They target **`https://traefik/`** and carry the virtual host in the module's
  `Host` header and `tls_config.server_name`, rather than targeting the FQDN:
  a container on `backend_net`/`egress_net` cannot reach the host's LAN address,
  and every FQDN resolves to exactly that address. Probing by name through the
  edge keeps the certificate check meaningful and still exercises the router,
  the middleware chain and the backend. Redirects are not followed: an
  unauthenticated UI answers 302 to the SSO provider, and following it would
  resolve a different hostname from inside the network.

`probe_ssl_earliest_cert_expiry` feeds `Probe target certificate expiring`
(14 days, `for: 1h`). It complements `TLS certificate expiring`, which reads
Traefik's own `traefik_tls_certs_not_after` and therefore only sees certificates
this edge serves; the probe metric covers targets outside it.

Container-level metrics come from the privileged `cadvisor` container
(`apps.observability.cadvisor.enable`, image pinned by `cadvisor_version`,
scraped by the `cadvisor` job); its three rules read `container_*` series, so a
stopped container shows up as a gap rather than a silence. Collection is scoped
to what the container panels and rules read: `housekeeping_interval` is 15s (the
1s default re-walks every cgroup of every container each second) and the
collectors nothing consumes (`advtcp`, `tcp`, `udp`, `app`, `process`,
`hugetlb`, `resctrl`, `memory_numa`, `referenced_memory`, `cpu_topology`,
`perf_event`) are disabled in `roles/observability/vars/main.yml`. `sched` stays
enabled because the cadvisor dashboard reads `container_cpu_schedstat_*`.
Re-enabling a family is a deliberate memory/TSDB cost: the connection-state
family alone emits more series than the whole rest of the scrape set, and the
result lands in both Prometheus' heap and the cadvisor container's own RSS.

Prometheus runs with a Go soft memory limit derived from its cgroup cap
(`apps.observability.prometheus.gomemlimit_ratio`, default `0.7`, applied only
while `mem_limit` is set): the runtime's 0.9 default leaves no room for
non-heap RSS, so the heap sawtooth peaks at the hard cap and a container sitting
"near its limit" is usually a GC peak rather than a shortage.

Prometheus retention is time-based (`apps.observability.prometheus.retention`,
30d) plus an optional size cap (`apps.observability.prometheus.retention_size`,
e.g. `6GB`, empty = uncapped) so a busy host cannot fill the disk with series growth
before the time window expires.

The near-limit rule (`infra-container-memory`) compares the ratio's
**15-minute minimum** with 0.9, i.e. it fires only when a container stayed
above that ratio for the whole window. A single heap peak or a scrape
fluctuation does not notify; a container genuinely pinned at its cap does.

The swap alert (`infra-swap-thrash`) reads **page-in** only —
`rate(node_vmstat_pswpin[5m]) * 4096` above 100 KiB/s for 15m. Page-out is
background reclaim of cold anonymous pages and fires on every backup window
without user impact; page-in is where a faulting task actually stalls. Memory
exhaustion itself is covered by `infra-memory-available-low` and
`infra-memory-pressure` (PSI), so the swap rule only reports sustained thrash.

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
`ntfy-heartbeat` with a weekly repeat instead of the normal interval. When
`ntfy_enable` is off the operator contact-point/notification-policy files are
still copied when file provisioning is on, but Grafana's built-in `empty` contact
point is deleted and the ntfy wiring is removed so an unrouted alert cannot vanish.

The optional contact point heartbeat is **operator content**: put
`contact-point-heartbeat.sh`, `.service` and `.timer` under `.config/grafana/`
(the committed reference files carry the schedule, the stack `.env` path and the
test logic). The script reads the Grafana/ntfy credentials from the stack `.env`,
so the operator files carry no secret. Grafana file provisioning + ntfy must be
on, and either all three files are present (the role installs and enables the
timer) or none (it removes the units); an incomplete set fails the deploy.

## Grafana dashboards

Grafana dashboards are **per-host files**, not role templates: the committed
example carries only a minimal sample (`inventory/host_vars/example/.config/grafana/dashboards/example.json`);
the live nine-dashboard reference set (`node-exporter`, `zfs`, `gpu`, `netbird`,
`remnawave`, `crowdsec`, `traefik`, `pve`, `cadvisor`) lives in the gitignored
operator directory `inventory/host_vars/<hostname>/.config/grafana/dashboards/`
and is copied per host from there. The file provider uses
`allowUiUpdates: false`, so the files are the source of truth; a dashboard
created in the UI can be exported (Dashboard → Share → Export) into the host
directory and then removed from the UI.

`node-exporter` is grafana.com 25839 (Node Exporter Full v2) imported in full and
wired to this fleet's labels (`job=node-exporter`, `instance=<hostname>`), one
host per view; the InfiniBand section is removed (no IB fabric here) and the
CPU/RAM/SWAP/RootFS/Uptime stats are enlarged. The view follows the `node_*`
names, not the exporter implementation, so an OpenWrt router's
`prometheus-node-exporter-lua` instance joins it through the same job; that
exporter ships only its configured collector families, so the PSI, diskstat,
interrupt and remaining `node_scrape_collector_*` panels stay empty for it while
CPU, memory, filesystem, load and network populate.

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

## Per-host Grafana content (user-managed, gitignored)

Dashboards and alert rules are **only** read from the per-host directory; the
role renders no built-in dashboards or rules. A host without the directory gets
no dashboards and no alert rules (contact points and notification policies are
still provisioned while ntfy is enabled), so nothing is created behind the
operator's back.

```
inventory/host_vars/<hostname>/.config/grafana/
  dashboards/*.json      # every dashboard this host should have
  alerting/rules.yml     # every alert rule this host should have
```

The hidden `.config/` directory is required: Ansible's `host_vars/<hostname>/`
loader reads non-hidden files recursively as host variables, so a plain
`config/grafana/` would inject `apiVersion`/`groups`/`rules` into the host's
variables. Hidden entries are skipped, and the directory is gitignored with the
rest of the host dir.

- `dashboards/*.json` are copied byte-for-byte into
  `grafana/provisioning/dashboards/`. Deleting a file here removes the dashboard
  on the next deploy (`disableDeletion: false`). `allowUiUpdates: false` keeps
  the file authoritative: edit the JSON (or export a UI-built dashboard into the
  directory) and re-deploy.
- `alerting/rules.yml` is copied verbatim to
  `grafana/provisioning/alerting/rules.yml`. Keep every `uid` unique (`infra-*`
  is the reference set, `user-*` is the operator's own). **Grafana 13.x cannot
  delete a file-provisioned rule**: removing it from the file stops managing it
  but leaves the rule in Grafana (the `deleteRules` directive and the
  provisioning API both fail with a provenance mismatch, see
  grafana/grafana#131777). Delete its rows from `alert_rule`,
  `alert_rule_version` and `alert_instance` in the Grafana database (stop the
  container first) or wait for the upstream fix.
- Grafana's own per-user state (theme, stars, saved searches) lives in the
  `grafana_data` SQLite volume and is not file-managed; dashboards/rules created
  in the UI must be exported into the directory to survive a fresh volume.

A minimal example (README + one dashboard + one rule) lives in
`inventory/host_vars/example/.config/grafana/`; the live reference set is the host's
gitignored `.config/grafana/`. The directory is gitignored for real hosts, like the
rest of `host_vars/<hostname>/`.

Datasources (with their correlations and signal links), dashboards, alert rules,
contact points and notification policies are copied from per-host
`.config/grafana/` files when `application.grafana_file_provisioning_enable` is true; the
`GF_*` environment is rendered by the role. Contact-point/notification-policy
files are copied whenever provisioning is on; only the built-in `empty` receiver
deletion is gated on `ntfy_enable`. The dashboard file provider sets
`allowUiUpdates: false`, so UI edits to those dashboards are not persisted.

`application.grafana_file_provisioning_enable` (default `true`) controls the whole
file-provisioning layer. Setting it to `false` removes every provisioning file
(datasources, dashboards, alert rules, contact points, notification policies) and
restarts Grafana, so all of those objects are then owned by Grafana's database and
must be maintained in the UI; the provisioned copies are deleted on restart, and
the signal links/correlations/dashboards are gone until they are re-created by
hand. Turning it back on re-renders the files and takes the objects over again.

## Signal links and correlations

The source of the click-through chain is `datasources.yml.j2`:

- **Metrics to logs**: a `query` correlation on the Prometheus data source
  (`instance` -> Loki `{host="${__value.raw}"}`, label "Logs").
- **Logs to metrics**: a `query` correlation on the Loki data source (`host` ->
  Prometheus `up{instance="${host}"}`, label "Metrics").
- **Metrics to traces**: Prometheus `exemplarTraceIdDestinations` (the `trace_id`
  exemplar opens the trace in Tempo).
- **Logs to traces**: Loki `derivedFields` (`trace_id=<hex>` in the log line opens
  the trace in Tempo).
- **Traces to logs/profiles/metrics**: Tempo `tracesToLogsV2` (Loki),
  `tracesToProfiles` (Pyroscope, `process_cpu` profile type) and
  `tracesToMetrics` (Prometheus `traces_spanmetrics_*`).

Tempo runs its `metrics-generator` (`service-graphs` + `span-metrics`) and
remote-writes the derived series (`traces_spanmetrics_calls_total`,
`traces_spanmetrics_latency_bucket`, `traces_service_graph_*`) into Prometheus,
which is why the Prometheus command carries
`--web.enable-remote-write-receiver`. The span-to-metrics panel therefore only
returns data once traces have arrived; it is not a store of its own.

Correlations have two types: `query` (runs a target-datasource query with
`${field}` variables and optional `regex`/`logfmt` transformations) and
`external` (opens an external URL). They are provisioned as a `correlations:`
block under the *source* datasource, so a restart or a fresh Grafana volume
re-creates them; correlations created in the UI live only in the database.
The links appear only when the required data exists (a `trace_id` in the log
line, span profiles carrying `pyroscope.profile.id`, ...).

## Tuning a scrape job per host

Every job belongs to the operator, so a host declares the jobs it wants in
`.config/prometheus/*.yml`; the role contributes only `global`. When several
fragments touch `scrape_configs` the merge keeps one entry per `job_name`
(`dedupe_by_key`), so splitting a host's jobs over files cannot produce a
duplicate that Prometheus refuses to load.

## Telemetry and update-check audit

Every container in the deployed stack was audited for vendor analytics, usage
pings, error reporting and update checks. The application switches are
per-container `apps.yml` knobs, validated by `inventory/apps_schema.yml` and
derived in the owning role's `defaults/`:

- `apps.<role>.<app>.telemetry_enable` — vendor analytics/error reporting,
  default `false`.
- `apps.<role>.<app>.update_check_enable` — outbound release/version check,
  default `true` where the application separates it from telemetry.

| Containers | `apps.yml` knobs | Rendered control |
|---|---|---|
| `grafana` | `observability.grafana.telemetry_enable`, `update_check_enable` | `GF_ANALYTICS_REPORTING_ENABLED`, `GF_ANALYTICS_CHECK_FOR_UPDATES`, `GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES` |
| `loki` | `observability.loki.telemetry_enable` | `analytics.reporting_enable` in the role template |
| `tempo` | `observability.tempo.telemetry_enable` | `usage_report.reporting_enable` in the role template |
| `pyroscope` | `observability.pyroscope.telemetry_enable` | `analytics.reporting_enable` in the role template and `-usage-stats.enable` |
| `alloy` | `observability.alloy.telemetry_enable` | `--disable-reporting` omitted when enabled |
| `infisical`, `infisical_redis` | `dev.infisical.telemetry_enable`, `update_check_enable` | `TELEMETRY_ENABLED`, `DISABLE_UPDATE_CHECK` |
| `authentik_server`, `authentik_worker` | `infra.authentik.telemetry_enable`, `update_check_enable` | `AUTHENTIK_DISABLE_STARTUP_ANALYTICS`, `AUTHENTIK_ERROR_REPORTING__ENABLED`, `AUTHENTIK_DISABLE_UPDATE_CHECK` |
| `arcane` | `infra.arcane.telemetry_enable`, `update_check_enable` | `ARCANE_ANALYTICS_ENABLED`, `ARCANE_UPDATE_CHECK_ENABLED` |
| `traefik` | `infra.traefik.telemetry_enable`, `update_check_enable` | `global.sendAnonymousUsage`, `global.checkNewVersion` in the role template |
| `n8n` | `productivity.n8n.telemetry_enable`, `update_check_enable` | `N8N_DIAGNOSTICS_ENABLED`, `N8N_VERSION_NOTIFICATIONS_ENABLED` |
| `gitlab` | `dev.gitlab.telemetry_enable` | `gitlab_rails['usage_ping_enable']` in the role template |
| `changedetection` | none — fixed `DISABLE_VERSION_CHECK=true` | not an `apps.yml` knob: its only version-check switch also submits `app_guid`/`watch_count` telemetry, so update checks stay disabled while telemetry is off |
| `homarr` | `infra.homarr.telemetry_enable` | analytics `serverSetting.analytics.enableGeneral` converged in the shared Postgres; Homarr has no environment switch and `NO_EXTERNAL_CONNECTION` would also block integrations |
| `navidrome` | `hms.navidrome.telemetry_enable` | `ND_ENABLEINSIGHTSCOLLECTOR` |
| `feishin` | `hms.feishin.telemetry_enable` | `ANALYTICS_DISABLED` |
| `sonarr`, `sonarr-4k`, `radarr`, `radarr-4k`, `lidarr`, `prowlarr`, `whisparr` | `hms.<app>.telemetry_enable` | `<APP>__LOG__ANALYTICSENABLED` |
| `nextcloud_app`, `nextcloud_cron` | `productivity.nextcloud.telemetry_enable`, `update_check_enable` | `survey_client` app and system `updatechecker` converged through `occ`; Nextcloud has no env switch for either |
| `crowdsec_blocklist_import` | `infra.crowdsec_blocklist_import.telemetry_enable` | `TELEMETRY_ENABLED` |
| `crowdsec` | `infra.crowdsec.telemetry_enable` | `api.server.disable_usage_metrics_export` in the role base of `.config/crowdsec/config.yaml.local` (merged under the operator fragment) |
| `seerr` | `hms.seerr.update_check_enable` | `main.versionCheck` in the Seerr settings volume, converged by the role and restarted only when it changes |
| `shumoku` | `dev.shumoku.update_check_enable` | `SHUMOKU_UPDATE_CHECK` |
| `autobrr` | `hms.autobrr.update_check_enable` | `AUTOBRR__CHECK_FOR_UPDATES` |

The defaults keep the privacy-first baseline: telemetry off for every app that
exposes a control, independent update checks on, and Changedetection version
checks fixed off because its only switch also submits `app_guid`/`watch_count`
telemetry. Changing a knob in `apps.yml` updates the role-rendered
environment/configuration or converges the database/application setting on the
next deploy; there is no live-only edit, duplicate telemetry setting in
`.config/<app>/` fragments, or `apps.yml` field for Changedetection.

Remnawave's image sets `PM2_DISABLE_VERSION_CHECK=true` and
`PRISMA_HIDE_UPDATE_MESSAGE=true` by default; these suppress PM2 and Prisma
tool notices rather than product telemetry and can be overridden in a compose
environment, but Remnawave exposes no vendor analytics/update-check setting in
this stack, so no `apps.yml` telemetry/update knob is exposed for it and its
defaults stay in place.

The remaining deployed containers expose no vendor telemetry switch in their
image or role configuration: `blackbox_exporter`, `cadvisor`, `prometheus`,
`netbird_exporter`, `nvidia_gpu_exporter`, `fluent-bit`, `opensearch`,
`opensearch-dashboards` (search usage telemetry is off by default and no
outbound telemetry plugin is enabled), `postgres`, `valkey`, `socket_proxy`,
`apprise`, `collabora`, `mdd-sim-gateway-control`, `mdd-sim-gateway-egress`,
`mdd-sim-gateway-hardware`, `ntfy`, `obsidian_couchdb`, `searxng`,
`vaultwarden`, `audiobookshelf`, `bazarr`, `bindery-abs`, `bindery-cwa`,
`calibre_web_automated`, `cleanuparr`, `dispatcharr`, `epg`, `flaresolverr`,
`immich_server`, `immich_ml`, `immich_postgres`, `immich_redis`, `jellyfin`,
`kapowarr`, `komga`, `nginx-iptv`, `qbittorrent`, `recyclarr` (OTLP export is
opt-in and unset), `sabnzbd`, `storyteller`, `subgen`, `borgui`,
`borgui_socket_proxy`, `crowdsec_web_ui`, `n8n_sandbox_api`,
`n8n_sandbox_runner`, `nextcloud_imaginary`, `nextcloud_push`,
`nextcloud_whiteboard`, `remnawave`, `remnawave-db`, `remnawave-redis`,
`it_tools`, `netbox`, `sub_store`, and the `postgres`/`valkey`/`redis`
database sidecars.
