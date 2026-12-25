# Documentation

Reference docs for this project. Start with [`../README.md`](../README.md) (setup + variables) and [`../AGENTS.md`](../AGENTS.md) (conventions, commands, gotchas).

| Doc | Covers |
|---|---|
| [architecture.md](architecture.md) | Execution model, deploy phases, Docker networks, storage roots, TLS |
| [images.md](images.md) | Image version baseline (component → var) + Renovate/toolchain policy |
| [gpu.md](gpu.md) | GPU-capable image variants + multi-GPU pinning |
| [netbird.md](netbird.md) | NetBird client agent + metrics transport |
| [dmz-isolation.md](dmz-isolation.md) | Macvlan containers on a DMZ VLAN + the host-side isolation rules |
| [backup-restore.md](backup-restore.md) | Backup backends, restore runbook, gotchas |
| [RUNBOOK.md](RUNBOOK.md) | Manual verification checklist for a disposable host |
| [components/infra.md](components/infra.md) | infra: edge/security/auth, homarr, dockhand, arcane, netbird, remnawave, sub-store, CrowdSec (LAPI/web UI/blocklist importer) |
| [components/authentik.md](components/authentik.md) | Authentik SSO/OIDC provisioning |
| [components/db.md](components/db.md) | Shared Postgres + Valkey |
| [components/observability.md](components/observability.md) | Grafana / Prometheus / Loki / Tempo / Pyroscope / Alloy |
| [components/productivity.md](components/productivity.md) | vaultwarden / n8n / searxng / nextcloud / obsidian / ntfy / apprise |
| [components/dev.md](components/dev.md) | netbox / gitlab / infisical |
| [components/netbox-topology.md](components/netbox-topology.md) | NetBox desired topology (`.config/netbox/topology.yml` or `.j2`) and reconciler |
| [components/shumoku.md](components/shumoku.md) | Shumoku: NetBox-backed topology visualization |
| [components/hms.md](components/hms.md) | media stack, Whisparr notes, bindery instances |
| [components/recyclarr.md](components/recyclarr.md) | TRaSH/Recyclarr config reference, sync workflow, instance layout |
| [components/hms-wiring.md](components/hms-wiring.md) | pair-by-pair media-stack wiring recipes (credentials, paths, failure modes) |
| [components/backup.md](components/backup.md) | borg-ui scheme |
| [components/helpers.md](components/helpers.md) | shared helpers library (parameter contracts) |
| [esim-gateway/README.md](esim-gateway/README.md) | Standalone eSIM gateway, not deployed by `site.yml`: architecture, the three identities, glossary |
| [esim-gateway/selection.md](esim-gateway/selection.md) | eSIM card / reader / module selection, EID prefix ledger, carrier-risk model |
| [esim-gateway/runbook.md](esim-gateway/runbook.md) | eSIM acceptance test, profile writing and switching, failure decision tree |
