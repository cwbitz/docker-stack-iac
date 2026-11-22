# IDS log backend benchmark

A self-contained harness for choosing the search backend that sits behind the
openwrt-iac IDS slices (Suricata EVE, Snort3 `alert_json`, CrowdSec). It runs one
backend at a time with the same synthetic corpus, the same shipper shape and the
same six canonical queries, then records resource use, ingest completeness and
query latency.

Nothing here is deployed to a managed host. It is a disposable `docker compose`
project: run it on a scratch VM, keep the results, delete the project.

## Candidates

| Profile | Backend | Query language | UI under test |
|---|---|---|---|
| `loki` | Grafana Loki 3.7 | LogQL | Grafana |
| `elasticsearch` | Elasticsearch 9.5 | Query DSL | Grafana |
| `opensearch` | OpenSearch 3.10 | Query DSL | Grafana + OpenSearch Dashboards |
| `victorialogs` | VictoriaLogs 1.54 | LogsQL | Grafana |
| `quickwit` | Quickwit 0.9 | Query DSL (Tantivy) | Quickwit UI |
| `graylog` | Graylog 7.2 (+ Mongo, OpenSearch) | Lucene | Graylog UI |
| `openobserve` | OpenObserve 1.1 | SQL / ES DSL | OpenObserve UI |

Loki is the baseline because it already runs in the observability stack; the
others are the replacements under evaluation.

## Restricted networks

Docker Hub blobs are served from a CDN that some networks block while the
registry API itself answers. If `docker pull` stalls at "Waiting" while
`curl https://registry-1.docker.io/v2/` returns 401, add a mirror to
`/etc/docker/daemon.json` (`registry-mirrors`) and retry; the Elastic image
comes from `docker.elastic.co`, which is a separate host and is not mirrored.
Keep the mirror configuration out of the repository — it is host state.

## Prerequisites

- Docker Engine + Compose v2 on the test host, 8 GB RAM free, 40 GB disk free.
- `python3` on the host (only the harness scripts use it, not the backends).
- Nothing else: images are pulled on first run and pinned in `compose.yml`.

## Run one backend

```sh
cd bench
./run.sh elasticsearch 30     # backend, generation minutes
# .cache/bench.env is generated from .env.example on first run
```

`run.sh` prints a live `docker stats` sample, then writes:

- `results/<backend>-<UTC stamp>.json` — machine-readable run record
- `results/RESULTS.md` — appended human-readable row

To look at a backend's UI against the data a run left behind (no generator, so
the dataset stays frozen):

```sh
./view.sh elasticsearch 33000   # Grafana on 127.0.0.1:33000
./view.sh opensearch 33002      # Grafana + OpenSearch Dashboards :5601
./view.sh quickwit              # Quickwit UI :7280
```

Only one Grafana runs at a time: every stack shares the compose project and the
port is the knob, while each backend keeps its own data volume.

Teardown is explicit so a failed run stays inspectable:

```sh
docker compose --profile elasticsearch down -v      # drop data
docker compose --profile elasticsearch down         # keep volumes
```

## What is measured

| Metric | How | Why it decides the choice |
|---|---|---|
| Ingest completeness | indexed count / generated count | a fast backend that drops events is useless |
| Ingest lag | newest indexed timestamp vs generator stop time | alerting needs seconds, not minutes |
| Query p50 / p95 | each canonical query run 5 times | dashboard refresh has to stay interactive |
| RSS per container | `docker stats --no-stream` | the host runs Prometheus/Loki/Tempo already |
| Disk per 10k events | named-volume size / generated events | drives the retention budget, independent of run length |
| Full-text hit | fixed IOC query returns the seeded rows | the hunting workflow |
| Cross-source hit | the same IP matched across the EVE and device-syslog streams | one timeline for IDS + DNS/CrowdSec |

Canonical queries live in `queries/<backend>.json` and are identical in intent:

1. `count_15m` — events in the last 15 minutes
2. `top_signature` — top 10 alert signatures
3. `top_src` — top 10 source addresses
4. `severity` — alert severity distribution
5. `ioc_text` — full-text search for a seeded marker string
6. `ioc_correlation` — the same marker IP across EVE and device syslog
7. `dest_port_24h` — top destination ports over 24 hours

The corpus is two streams: EVE JSON and device syslog (dnsmasq/honk/CrowdSec
shapes) written next to it, so `ioc_correlation` measures whether the backend
can put the sensor and the router on one timeline.

## Grafana dashboards and plugins

- `elasticsearch` and `loki` ship a dashboard (`grafana/dashboards/<backend>/`);
  OpenSearch and VictoriaLogs get a provisioned datasource and the same four
  panels are a port of one of those files using `queries/<backend>.json`.
- The Loki profile also provisions two alert rules (`ids-alert-rate`,
  `ids-silent`) so the alerting experience is part of the comparison; the
  Prometheus-side equivalents for the real stack live in
  `inventory/host_vars/example/.config/grafana/alerting/rules.yml`.
- Grafana installs the OpenSearch and VictoriaLogs datasource plugins on start
  (`GF_INSTALL_PLUGINS`), so the first start needs egress to `grafana.com`.
- Quickwit, Graylog and OpenObserve are judged in their own UIs; their query
  specs in `queries/` document the exact searches to reproduce by hand.

## Decision rules

Suggested pass line for a home-lab sensor at 200 eps sustained:

- ingest completeness ≥ 99.5 %, ingest lag < 5 s
- query p95 < 3 s for all six queries
- total RSS < 2 GB (or < 4 GB if it replaces both Loki and a search tier)
- 30-day retention fits the disk budget

Record the numbers, not impressions; the free-text "UI experience" column is the
only subjective field and it is last.

## Known limits (read before trusting a row)

- The corpus is synthetic: realistic field shapes and cardinality, not real
  traffic. Absolute throughput numbers are host-specific; compare rows, not
  vendors.
- GeoIP enrichment is emulated with pre-enriched fields (`src_geo_country`), so
  the harness measures the store and query path, not the enrichment pipeline.
- Each backend is fed by Vector over its native or compatibility API; the
  Graylog path uses a GELF HTTP input and the Quickwit path its ingest API, so
  the shipper cost differs slightly per row. Retries are bounded (2 attempts):
  an unreachable sink shows up as lost events in completeness instead of
  silently duplicating the index.
- Graylog, Quickwit and OpenObserve are judged in their own UI; the other four
  are judged in the Grafana instance this project starts. Only Elasticsearch and
  Loki carry a prebuilt dashboard, so UI impressions for the rest come from
  reproducing the queries by hand — say so when you record them.
- `mem_limit` values are deliberate and equal-ish (1–2 GB) so one backend cannot
  starve the host; they are not tuned per product.
- OpenObserve is not measured: 1.1.2 rejects the Elasticsearch-compatible search
  route this harness uses and wants its own `query.sql` API with a native ingest
  path, so wiring it fairly is a separate task.
- Graylog indexes custom GELF fields as keywords: field-exact filters work, a
  bare term only matches `short_message`, which is why the harness puts the
  event type, signature and message into that field.
