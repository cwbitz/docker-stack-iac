# Tempo per-host content

The role renders only the startup minimum (HTTP port, OTLP receivers, local trace
storage) and the telemetry switch
(`apps.observability.tempo.telemetry_enabled`). `tempo.yml` is the reference
for the rest: the metrics generator that remote-writes into Prometheus and its
overrides.

A host that leaves the file out still accepts traces; the span-metrics panels
stay empty until the generator is declared here.
