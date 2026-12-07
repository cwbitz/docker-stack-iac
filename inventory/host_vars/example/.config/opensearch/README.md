# OpenSearch stack per-host content

- `alerting.yml` — `ntfy_topic_snort3`, the ntfy topic the OpenSearch alerting
  monitors deliver to (default `snort_alerts`). Grafana keeps its own topic in
  `.config/grafana/alerting/contact-points.yml`; subscribe to the streams you
  want on the client.
- The GeoIP database is downloaded by the role into the stack directory; do not
  place it here.
