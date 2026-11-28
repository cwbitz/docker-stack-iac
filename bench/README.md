# Suricata IDS stack: OpenSearch + OpenSearch Dashboards

The chosen IDS monitoring stack. One engine, one UI, one alerting path:

| Layer | Component |
|---|---|
| storage/search | **OpenSearch 3** (`127.0.0.1:9200`) |
| UI | **OpenSearch Dashboards 3** (`127.0.0.1:5601`) |
| shipping | **Vector** (`ingest/vector-opensearch.toml`) |
| corpus (test) | `gen/gen_eve.py` (EVE + device syslog) |

Grafana, Loki, Elasticsearch, VictoriaLogs, Quickwit, Graylog and OpenObserve
were removed from this stack; their evaluation results stay under `results/`.

## Two variants (compare, then pick one)

| Variant | Bring up | UI | Panels |
|---|---|---|---|
| **A — pure OS + OSD** | `docker compose up -d` | OSD `http://127.0.0.1:5601` → *Suricata IDS (OpenSearch)* | 21 (no maps; top values as single-row tables) |
| **B — OS + OSD + Grafana** | `docker compose --profile metrics up -d` | Grafana `http://127.0.0.1:33000` (admin/idsbench-admin) → *Suricata IDS (OpenSearch + Prometheus)* | 19 including both geomaps and the metrics row |

Variant B adds Prometheus, a mock `ids_*` exporter (`metrics/ids_metrics.py`,
standing in for the router's node exporter) and Grafana provisioned with the
OpenSearch and Prometheus datasources. Metrics stay pull-based; events stay
pushed by Vector.

```sh
./run.sh 3        # fresh corpus, ingest, provision UI/alerts/AD, measure
./view.sh         # start the stack without re-ingesting
```

`run.sh` calls `opensearch/provision.py`, which creates (idempotently):

- index pattern `suricata-*` (time field `eve_time`),
- 17 visualizations and the **Suricata IDS (OpenSearch)** dashboard,
- alerting monitors `IDS: alert rate spike` and `IDS: engine silent`,
- the anomaly detector `ids-alert-volume` (per-signature alert volume,
  1-minute buckets, started automatically).

## Panels

`Suricata IDS (OpenSearch)` carries: Events, Alerts, Alert signatures, Alert
category, Severity, Protocol, Destination ports, Top sources, Source countries,
Type rules, Signature ID, Alert severity 1/2/3 timelines, Signature heatmap,
Source IPs over time (stacked) and Raw events.

OpenSearch Dashboards supports every panel type used here (metric, pie/donut,
bar, line, heatmap, table). The two **map** panels from the reference design are
not included: OSD Maps needs a base-map/tile provider configured per deployment
(`map.opensearch.org` is not reachable from every network), so a map panel
would render empty. Add it in the UI once a tile source is chosen.

## Alerting best practice for this data set

| Signal | Where | Threshold (starting point) |
|---|---|---|
| alert rate spike | monitor `IDS: alert rate spike` | > 200 alerts in 5 min |
| sensor silent | monitor `IDS: engine silent` | 0 events in 10 min |
| per-signature volume anomaly | detector `ids-alert-volume` | AD grade > 0.7, 1-min buckets |
| new signature first seen | add a monitor on `alert.signature.keyword` with a 24h baseline | > 0 in the last 15 min |
| drops/asymmetry | not in the log stream: scrape the device's `ids_*` metrics (Prometheus) | — |

The monitors ship with **no actions** (`actions: []`) so they cannot page anyone
until an operator attaches a destination. Add a webhook/Slack/email action in
the Alerting UI or via `POST /_plugins/_alerting/monitors/<id>/_execute` payloads.

Anomaly detector results are queryable at
`/_plugins/_anomaly_detection/detectors/<id>/_results`; to turn them into
notifications use an **anomaly detector monitor** in the Alerting UI, or export
the grade into an index and alert on it.

## Device side (openwrt-iac)

The router ships EVE with `suricata.forward`; point it at this collector:

```yaml
suricata:
  forward:
    enabled: true
    url: "https://<collector>/ingest/..."   # Vector source endpoint
    format: ndjson
```

`snort3` writes `alert_json.txt`; the same shipper concept applies (a Vector
source per format). The device-side `suricata.forward` already supports NDJSON
and Loki payloads; for this stack use NDJSON into Vector.

## Limitations

- Corpus is synthetic; the measurements under `results/` are comparative, not
  production capacity numbers.
- The dashboards were provisioned through the saved-objects API and verified to
  exist; visual layout should be eyeballed once in the browser.
- Maps and anomaly-detector actions need operator configuration as described
  above.
