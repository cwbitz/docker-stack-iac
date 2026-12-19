# Loki per-host content

The role renders only what Loki needs to start (auth off, the HTTP port,
filesystem storage under `/loki`, the tsdb/v13 schema) and the telemetry
switch (`apps.observability.loki.telemetry_enabled`). `loki.yml` is the
reference for the rest — retention and the compactor that enforces it:

```yaml
limits_config:
  retention_period: 720h
compactor:
  working_directory: /loki/compactor
  retention_enabled: true
  delete_request_store: filesystem
```

Without a retention block Loki keeps every stream forever. Fragments are merged
in filename order over the startup minimum.
