# Snort3 IDS stack: OpenSearch + OpenSearch Dashboards

The chosen IDS monitoring stack. One engine, one UI, one alerting path:

| Layer | Component |
|---|---|
| storage/search | **OpenSearch 3** (`127.0.0.1:9200`) |
| UI | **OpenSearch Dashboards 3** (`127.0.0.1:5601`) |
| shipping | **Vector** (`ingest/vector-opensearch.toml`) |
| corpus (test) | `gen/gen_alerts.py` (Snort3 `alert_json` + collector GeoIP) |

Grafana, Loki, Elasticsearch, VictoriaLogs, Quickwit, Graylog and OpenObserve
were removed from this stack; their evaluation results stay under `results/`.

## Two variants (compare, then pick one)

| Variant | Bring up | UI | Panels |
|---|---|---|---|
| **A — pure OS + OSD** | `docker compose up -d` | OSD `http://127.0.0.1:5601` → *Snort3 IDS (OpenSearch)* | 23 (with both maps) |
| **B — OS + OSD + Grafana** | `docker compose --profile metrics up -d` | Grafana `http://127.0.0.1:33000` (admin/idsbench-admin) → *Snort3 IDS (OpenSearch + Prometheus)* | 19 including both geomaps and the metrics row |

Variant B adds Prometheus, a mock `snort3_*` exporter (`metrics/ids_metrics.py`,
standing in for the router's `engine-metrics.py`) and Grafana provisioned with
the OpenSearch and Prometheus datasources. Metrics stay pull-based; events stay
pushed by Vector.

```sh
./run.sh 3        # fresh corpus, ingest, provision UI/alerts/AD, measure
./view.sh         # start the stack without re-ingesting
```

`run.sh` applies the Snort3 index templates from `opensearch/schema.py` before
the generator starts (the mapping is the role's `FIELD_TYPES`, so the bench
measures the same field types as the deployed stack). A manual
`docker compose up -d` starts the generator too, so run
`python3 opensearch/schema.py` first or the first index is created with dynamic
mappings. `run.sh` then calls `opensearch/provision.py`, which creates
(idempotently):

- index pattern `snort3-*` (time field `alert_time`),
- 23 visualizations and the **Snort3 IDS (OpenSearch)** dashboard,
- alerting monitors `IDS: alert rate spike` and `IDS: engine silent`,
- the anomaly detector `ids-alert-volume` (per-signature alert volume,
  1-minute buckets, started automatically).

The corpus is Snort3 `alert_json`: flat records with `seconds`/`alert_time`,
`sid`/`gid`/`rev`, `msg`, `class`, `priority`, the address/port pair, and the
collector's GeoIP output (`src_geo_country`, `src_geo_latitude`/`_longitude`
and the destination equivalents, the harness's projection of the stack's
`*_geo_location`). The bench ingests only this stream; the router's syslog
stays in Loki in the real stack.

## Panels

`Snort3 IDS (OpenSearch)` carries: Alerts, Priority 1 alerts, Alert signatures,
Alert category, Priority, Protocol, Destination ports, Top sources, Source
countries, Action, Signature ID, Alert priority 1/2/3 timelines, Signature
heatmap, Source IPs over time (stacked), both maps and Raw events.

OpenSearch Dashboards supports every panel type used here (metric, pie/donut,
bar, line, heatmap, table, Vega). The two **map** panels render a bundled
country atlas instead of an OSD tiles provider, so they work on a LAN-only
deployment.

## Alerting best practice for this data set

| Signal | Where | Threshold (starting point) |
|---|---|---|
| alert rate spike | monitor `IDS: alert rate spike` | > 200 alerts in 5 min |
| sensor silent | monitor `IDS: engine silent` | 0 events in 10 min |
| per-signature volume anomaly | detector `ids-alert-volume` | AD grade > 0.7, 1-min buckets |
| new signature first seen | add a monitor on `msg` with a 24h baseline | > 0 in the last 15 min |
| drops/asymmetry | not in the log stream: scrape the device's `snort3_*` metrics (Prometheus) | — |

The monitors ship with **no actions** (`actions: []`) so they cannot page anyone
until an operator attaches a destination. Add a webhook/Slack/email action in
the Alerting UI or via `POST /_plugins/_alerting/monitors/<id>/_execute` payloads.

Anomaly detector results are queryable at
`/_plugins/_anomaly_detection/detectors/<id>/_results`; to turn them into
notifications use an **anomaly detector monitor** in the Alerting UI, or export
the grade into an index and alert on it.

## Device side (openwrt-iac)

The router ships Snort3 `alert_json` with `snort3.forward`; point it at this
collector:

```yaml
snort3:
  forward:
    enabled: true
    url: "https://<collector>/ingest/..."   # Vector source endpoint
    format: ndjson
```

The device-side forwarder posts NDJSON; use it unchanged for this stack.

## Limitations

- Corpus is synthetic; the measurements under `results/` are comparative, not
  production capacity numbers.
- The dashboards were provisioned through the saved-objects API and verified to
  exist; visual layout should be eyeballed once in the browser.
- Maps use flat `*_geo_latitude`/`*_geo_longitude` projections of the collector's
  GeoIP output; the deployed stack stores the same points as `*_geo_location`.
- Anomaly-detector actions need operator configuration as described above.
