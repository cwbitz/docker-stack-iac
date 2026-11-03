# CrowdSec per-host content

The role renders the required minimum: the acquisition of the host syslog and the
Traefik access log, the default remediation profiles (ban + ntfy), the HTTP
notification target, and the `config.yaml.local` override that exposes `/metrics`
on `6060` for the observability stack.

- `*.yml` (this directory) are merged over `config.yaml.local` in filename order
  (parser settings, `api.server`, extra `prometheus` options, ...).
- `acquis.d/*.yaml` are copied into the container's acquisition directory, so an
  extra log source is one file here and needs no role change:

```yaml
filenames:
  - /var/log/myapp/*.log
labels:
  type: myapp
```

The role asserts afterwards that `prometheus.enabled` and the `6060` listener
survive the merge, because Prometheus scrapes `crowdsec:6060`.
