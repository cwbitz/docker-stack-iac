# Prometheus per-host content

`rules/*.yml` are copied into the stack's `prometheus/rules/` directory, which is
bind-mounted at `/etc/prometheus/rules`, and `prometheus.yml` loads them with
`rule_files: /etc/prometheus/rules/*.yml`. A change reloads Prometheus (SIGHUP).

Scrape targets are not files here: declare them with `prometheus_extra_node_exporters`
(or the `prometheus_targets` list) in `host_vars/<hostname>/main.yml`.
