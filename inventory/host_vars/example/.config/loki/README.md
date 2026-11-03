# Loki per-host content

The role renders the required minimum (HTTP port 3100, filesystem storage under
`/loki`, the tsdb/v13 schema, and the retention floor plus the compactor that
enforces it) and merges the `*.yml` files of this directory over it in filename
order. A host needs no file here until it wants to differ from that.

```yaml
# keep three months instead of the shipped 30 days
limits_config:
  retention_period: 2160h
```

The role asserts the wiring afterwards (`server.http_listen_port`,
`common.path_prefix`, a non-empty `schema_config`), so a fragment cannot silently
point Grafana or the Alloy push endpoint at nothing.
