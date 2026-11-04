# Prometheus per-host content

The role renders the required minimum (global scrape/evaluation interval, the
`rule_files` entry, and the jobs every deployment needs) and merges the YAML
fragments of this directory over it, in filename order.

- `*.yml` (this directory) are merged into `prometheus.yml`. Add a job, raise a
  limit or override the global block by declaring only the keys you want; the
  merged result is written to `prometheus/prometheus.yml`.
- A job you restate **replaces** the one the role renders: entries of
  `scrape_configs` are matched by `job_name`, so a host that needs a different
  cadence for, say, the NetBird API exporter keeps one job instead of two:

```yaml
scrape_configs:
  - job_name: netbird-api
    scrape_interval: 120s
    scrape_timeout: 90s
    static_configs:
      - targets: ["netbird-exporter:8080"]
        labels:
          instance: "example-host"
          source: "local"
```
- `rules/*.yml` are copied into the stack's `prometheus/rules/` directory (bind
  mounted at `/etc/prometheus/rules`), which `prometheus.yml` loads with
  `rule_files: /etc/prometheus/rules/*.yml`. A change reloads Prometheus.
- `targets.d/*.yml` are Prometheus `file_sd` target files, copied verbatim into
  the stack and picked up by their prefix: `node-*.yml` by the `node-exporter`
  job, `zfs-*.yml` by the `zfs-exporter` job, `crowdsec-*.yml` by the
  `crowdsec-remote` job.

The role asserts the wiring the stack relies on after the merge (the declared
scrape interval, a non-empty `rule_files`, and the prometheus/node-exporter/
traefik/crowdsec jobs), so a fragment cannot silently cut the stack's own
metrics off.
