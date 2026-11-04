# Alloy per-host content

Alloy runs this directory (every `*.alloy` file, non-recursive) and the role
contributes no component of its own: the collection pipelines are operator
content. `00-collection.alloy` is the reference set — docker and journal logs into
Loki, the Traefik access log, the syslog receiver, OTLP into Tempo and the
self-scrape into Pyroscope.

Component names must stay unique across all files. Everything the container needs
to reach those backends (the DOCKER_HOST env, the mounted log directories, the
published syslog/OTLP ports) stays in the stack's compose definition.
