# Pyroscope per-host content

The role renders only the startup minimum (HTTP port, data directory) and the
telemetry switch (`apps.observability.pyroscope.telemetry_enabled`).
`config.yml` is the reference for the rest — limits and retention:

```yaml
limits:
  max_flamegraph_nodes_default: 8192
  compactor_blocks_retention_period: 720h
```

Fragments are merged in filename order over the startup minimum.
