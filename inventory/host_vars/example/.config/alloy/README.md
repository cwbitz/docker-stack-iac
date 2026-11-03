# Alloy per-host content

Alloy runs the stack's `alloy/` directory (every `*.alloy` file in it,
non-recursive), so the role renders `10-base.alloy` — the collection wiring this
stack needs (docker/journal/Traefik logs to Loki, OTLP to Tempo, the self-scrape
into Pyroscope) — and copies every `*.alloy` file of this directory next to it.

Add components in their own files; they are concatenated into one configuration
source:

```alloy
loki.source.file "app" {
  targets       = [{ __path__ = "/srv/app/*.log", job = "app", host = "example" }]
  forward_to    = [loki.write.endpoint.receiver]
}
```

Component names must stay unique across the whole directory (the base owns the
names it declares: `discovery.docker.containers`, `discovery.relabel.containers`,
`loki.source.docker.docker_logs`, `loki.relabel.host_journal`,
`loki.source.journal.host_logs`, `loki.source.file.traefik_access`,
`loki.write.endpoint`, `loki.relabel.syslog_hosts`, `loki.source.syslog.devices`,
`otelcol.receiver.otlp.traces`, `otelcol.exporter.otlp.tempo`,
`pyroscope.scrape.local`, `pyroscope.write.local`). The deploy validates the
directory with `alloy validate` before restarting the container.
