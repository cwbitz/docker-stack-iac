# OpenSearch stack per-host content

- `alerting.yml` — `ntfy_topic`, the ntfy topic the OpenSearch alerting monitors
  deliver to (default `opensearch_alerts`). Grafana keeps its own topic in
  `.config/grafana/alerting/contact-points.yml`; subscribe to both if you want
  every alert on the client.
- `*.toml` — fragments for Vector's `vector.toml` (the startup minimum plus these
  files, in filename order). A change restarts the `vector` container.
- The GeoIP database is downloaded by the role into the stack directory; do not
  place it here.
