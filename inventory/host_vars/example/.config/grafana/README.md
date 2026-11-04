# Per-host Grafana content (example)

Grafana reads dashboards and alert rules **only** from this directory, copied
per host by the observability role. A host without `.config/grafana/` gets no
dashboards and no alert rules.

```
.config/grafana/
  dashboards/*.json      # every dashboard this host should have
  alerting/rules.yml     # every alert rule this host should have (optional)
```

- Dashboards are plain Grafana JSON (Dashboard -> Share -> Export). The file
  provider is `allowUiUpdates: false`, so edit the file and re-deploy; a
  dashboard built in the UI must be exported here to survive a fresh volume.
- Alert rules use the Grafana provisioning format (`apiVersion: 1`, `groups:`).
  Keep `uid`s unique. Grafana 13 cannot delete a file-provisioned rule, so
  removing one from this file stops managing it but leaves it in Grafana.
- The `.config/` directory must stay hidden: Ansible's `host_vars/<host>/`
  loader reads non-hidden files recursively and would otherwise inject the
  YAML/JSON contents as inventory variables.
- The full reference set lives on the live host's gitignored `.config/grafana/`; this
  example only shows the shape.

## Provisioning files (operator-owned)

The role no longer renders Grafana's provisioning layer; it copies these files
into the stack's `grafana/provisioning/` tree when they exist:

| File | Provisioned as |
|---|---|
| `datasources.yml` | `provisioning/datasources/datasources.yml` (datasources, correlations, exemplars, derived fields) |
| `dashboards.yml` | `provisioning/dashboards/dashboards.yml` (the file provider) |
| `alerting/contact-points.yml` | `provisioning/alerting/contact-points.yml` |
| `alerting/notification-policies.yml` | `provisioning/alerting/notification-policies.yml` |
| `alerting/rules.yml` | `provisioning/alerting/rules.yml` |
| `dashboards/*.json` | `provisioning/dashboards/` |

Keep credentials out of these files. A contact point reads its password from the
container environment instead:

```yaml
password: "${NTFY_ALERT_PASSWORD}"
```

(Both env vars are rendered into the stack's `.env` from the vault by the role.)
