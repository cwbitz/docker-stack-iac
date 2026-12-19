# CrowdSec per-host content

The role renders only the local configuration base
(`config.yaml.local`, carrying `api.server.disable_usage_metrics_export` from
`apps.infra.crowdsec.telemetry_enabled`) and otherwise leaves configuration to
the operator content copied from this directory, so a host that provides none
runs on the image defaults — no log acquisition, no remediation and no
metrics.

- `acquis.yaml` — log sources. The reference acquires the host syslog and the
  Traefik access log the stack writes to
  `/var/lib/crowdsec/traefik-access.log`.
- `config.yaml.local` — the operator override merged over the role base (for
  example the `/metrics` listener on `6060` scraped by observability).
- `profiles.yaml` — remediation. The reference bans the source for 4h and
  routes the alert to the `crowdsec_alerts` notification.
- `alerting.yaml` — the HTTP target. The reference sends to ntfy with the
  basic-auth header read from `${NTFY_ALERT_AUTH}` in the container
  environment (the role derives it from the vault), so the file carries no
  credential. Remove this file and its `notifications:` references from
  `profiles.yaml` when ntfy is not enabled on the host.
- `acquis.d/*.yaml` — extra log sources, copied into the container's
  acquisition directory and pruned when no longer declared:

```yaml
filenames:
  - /var/log/myapp/*.log
labels:
  type: myapp
```

The role copies the four files above and `acquis.d/`, then restarts CrowdSec
when the copied content changes. Any other file in this directory is ignored.
