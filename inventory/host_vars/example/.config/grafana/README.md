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
