# Observability per-host content

- `overlay-publish-wait.service` — optional systemd oneshot that waits for the
  NetBird `wt0` interface before starting the containers published on the
  overlay. List those containers in the `for c in ...` loop (here `prometheus`
  and `loki`). Without the file the role installs no unit; a container that
  publishes on the overlay may then fail its first start on boot.
- `contact-point-heartbeat.*` lives under `.config/grafana/` with the rest of
  the Grafana content.
- `alerting.yml` — `ntfy_topic`, the ntfy topic both alert sources deliver to
  (Grafana's contact points in `.config/grafana/alerting/contact-points.yml`
  and the OpenSearch alerting monitors). Defaults to `grafana_alerts` when the
  file is absent; keep the two declarations in step so one subscription covers
  both.
