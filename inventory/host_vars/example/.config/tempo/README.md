# Tempo per-host content

The role renders the required minimum (HTTP port 3200, the OTLP receivers Alloy
forwards to, local trace storage under the mounted volume, the metrics-generator
wiring while Prometheus is enabled, and telemetry reporting off) and merges the
`*.yml` files of this directory over it in filename order. A host needs no file
here until it wants to change something (overrides, extra generators, ...).

The role asserts the wiring afterwards (port, both OTLP endpoints, the trace
storage path), so a fragment cannot silently stop trace ingestion.
