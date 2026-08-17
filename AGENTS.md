# AGENTS.md

Ansible control node for deploying Docker Compose application stacks onto managed Debian hosts. Managed hosts live in `inventory/hosts.yml` and change as needed — never hardcode specific host names, IPs, or group membership into docs, roles, or templates. Root playbook: `site.yml`.

Inventory uses **aliases** as inventory names (e.g. `local-node-01`); all real hostnames and internal IPs live only in the encrypted `inventory/group_vars/all/vault.yml` and are referenced via `{{ vault_* }}`. Never put a real hostname or internal IP into a committed file.

## Secrets and local-only files

- `inventory/group_vars/all/vault.yml` — **gitignored, never committed** (even encrypted) to eliminate brute-force risk. Encrypted real secrets: become pass, domain, admin email, Cloudflare token, host topology (`vault_hosts`), LAN macvlan subnet/gateway, core infra IPs. Schema reference: `inventory/group_vars/all/vault.yml.example` (redacted placeholders + usage instructions at top).
- `inventory/host_vars/*/vault_arcane.yml` — per-host generated Arcane secrets, gitignored via `**/vault*.yml`. Produced at deploy time by `roles/infra/tasks/arcane_tasks.yml`. Same pattern for `vault_crowdsec.yml` (LAPI bouncer API key, auto-registers the `traefik` bouncer via `BOUNCER_KEY_traefik` and consumed by the Traefik bouncer plugin), `vault_authentik.yml` (secret key, bootstrap token/password) and `vault_lgtm.yml` (Grafana admin password + Authentik OAuth client id/secret). Shared DB credentials live in `vault_db.yml` (Postgres superuser, Valkey password, one per-app `vault_db_pg_<app>_password` for authentik/netbox/n8n/pangolin/netbird/seerr/vaultwarden), provisioned by `roles/db/`. All per-host vault files are auto-loaded by the inventory once created.
- `roles/infra/templates/traefik/dynamic/routers.yml.j2` — gitignored; contains real internal hostnames that reveal the local network topology. Minimal schema reference: `routers.yml.j2.example`.
- `.ansible_cache/` — jsonfile fact cache (may contain host details).
- SSH keys the deploy expects, one per host: `~/.ssh/id_ed25519_<name>` (resolved via `ansible_ssh_private_key_file` in `group_vars/all/main.yml`, which binds to `ssh_key_name`). `ssh_key_name` defaults to `inventory_hostname` and is overridden per host in `hosts.yml` via `ssh_key_name: "{{ vault_hosts.<alias>.hostname }}"` so the key named after the real hostname resolves.
- Vault password file: `~/.ansible/vault_pass` (pointed to by `ansible.cfg`). Runs fail if the vault is encrypted and this is missing.

Committed (safe because vault-referenced): `inventory/hosts.yml`, `inventory/host_vars/<alias>/main.yml` (aliases only, no real hostnames), `inventory/group_vars/all/main.yml`.

## Commands

- Control node prerequisites:
  - Ansible core (currently 2.19.x) with Python 3 on the control node — run `ansible-galaxy collection list` to verify.
  - Dependency collections (from `requirements.yml`): `ansible-galaxy install -r requirements.yml` (community.docker `>=3.5.0`, community.general `>=8.0.0`, ansible.posix `>=1.5.0`).
  - `openssl` — used by the Arcane secret-provisioning tasks to generate ENCRYPTION_KEY/JWT_SECRET; the playbook fails fast with an install hint if missing.
  - Vault password file `~/.ansible/vault_pass` (pointed to by `ansible.cfg`); runs fail if the vault is encrypted and this is missing.
  - SSH client plus one private key per host (see Secrets section); `ssh-keygen` when generating keys.
  - WSL control nodes only: `wslpath` and `cmd.exe` — used by `ssh_key_base_dir` in `group_vars/all/main.yml` to resolve the Windows `~/.ssh`; both ship with WSL/Windows.
- Deploy baseline: `ansible-playbook site.yml` — runs Phase 1 (`system`), Phase 2 (`docker`, incl. networks), Phase 3 (`db`), Phase 4 (`infra` stacks).
- Focused runs: `ansible-playbook site.yml --tags <tag>`. Tags map to role/component names (`system`, `docker`, `timezone`, `packages`, `security`, `firewall`, `init`, `install`, `config`, `network`, `db`, and infra component tags below).
- Before touching a live host, dry-run: `ansible-playbook site.yml --tags <tag> --check --diff`.
- After topology/variable changes, bypass the 24h jsonfile fact cache: `ansible-playbook ... --flush-cache` (gathering is `smart`, cache in `.ansible_cache/`).

## Important gotchas

- `inventory/unparsed_is_failed: true` and `retry_files_enabled: false` — inventory errors are fatal, no retry files.
- Playbooks run against a production box; always target specific groups/tags rather than `all` for non-baseline work.
- `remote_user` defaults to `root` in `ansible.cfg` but `ansible_user` comes from `{{ sys_user }}` (deployed service account with sudo). Plays set `become: true`; each `host_vars/*/main.yml` supplies `ansible_become_pass: "{{ vault_become_pass }}"`.
- SSH hardening defaults: host key checking off (`StrictHostKeyChecking=no`), pipelining on, ControlPersist 60s. Don't "fix" these.

## Role layout

- One subtask file per app/component under `roles/<role>/tasks/`; role `main.yml` includes them with a matching component tag.
- `roles/infra/tasks/main.yml` includes sub-files by tag: `socket_proxy`, `crowdsec`, `traefik`, `authentik`, `lgtm`, `glance`, `dockhand`, `arcane`. Wired into `site.yml` as Phase 4 (`tags: [infra]`), after the `db` layer (Phase 3). Infra runs require role context (templates resolve relative to the role), so drive them via a playbook, not by pointing at a tasks file directly.
- `roles/db/` — shared database layer (`db` tag, `roles/db/tasks/main.yml`): two independent compose stacks serving every DB/broker-consuming app across infra/productivity/hms — `postgres` (Postgres 18.6) and `valkey` (Valkey 9.1.1). Mirrors the `roles/infra/` per-component layout: `main.yml` provisions the shared `vault_db.yml` secrets **once** (a single `host_secrets` call, since splitting the list across stacks would clobber each other's entries in the same vault file), then includes `tasks/postgres_tasks.yml` (`tags: [postgres]`) and `tasks/valkey_tasks.yml` (`tags: [valkey]`); templates live under `templates/postgres/` and `templates/valkey/`. Both stacks only attach `backend_net` (internal, no egress). Per-app roles/databases are created on first init via a rendered `initdb/00-create-apps.sql` (`/docker-entrypoint-initdb.d`); credentials are per-host encrypted `vault_db.yml` (PG superuser, Valkey password, one `vault_db_pg_<app>_password` per app). Wired into `site.yml` as **Phase 3, before infra**, so Authentik and the other apps can connect on first start. Postgres is tuned via a mounted read-only `postgresql.conf` (selected with `-c config_file=/etc/postgresql/postgresql.conf`, no `-c` value overrides; defaults `max_connections=200`, `shared_buffers=512MB`); Valkey auth is a `requirepass` in a mounted read-only `valkey.conf` (0600), never on the command line. Per-stack `.env` files are minimal (`PG_SUPERUSER` for postgres, `VALKEY_PASSWORD` for valkey, consumed by the healthcheck). Container names `db_postgres`/`db_valkey` are the stable service-name contract on `backend_net`; volumes are pinned via `name:` to `postgres_data`/`valkey_data` (independent projects).
- `roles/hms/` (arr stacks, downloaders, media_core) and `roles/productivity/` (gitlab, n8n, netbird, netbox, nextcloud, pangolin, sub_store, vaultwarden) are empty scaffolds (0 bytes) — expected WIP; don't treat them as broken.
- CrowdSec + Authentik: `roles/infra/tasks/crowdsec_tasks.yml` / `authentik_tasks.yml` deploy compose stacks. The CrowdSec bouncer runs **in-process as a Traefik plugin** (`maxlerebourg/crowdsec-bouncer-traefik-plugin`, `infra_traefik_crowdsec_plugin_version`) — not a container — so the only remaining forwardAuth service-name contract is `authentik_server:9000` (Authentik, referenced from `middlewares.yml.j2`). The plugin's LAPI key is rendered to `traefik/crowdsec_bouncer_key` (from `vault_crowdsec_bouncer_key`) and mounted ro; `crowdsec_tasks` runs **before** `traefik_tasks` in `main.yml` so the key exists first. Traefik downloads the plugin into the writable `traefik_plugins` volume (`/plugins-storage`) at startup via `egress_net`. CrowdSec reads container logs via `DOCKER_HOST=tcp://socket_proxy:2375` (GET-only, no raw docker socket) plus host `/var/log/auth.log`; the bouncer key and all Authentik secrets are per-host encrypted vault files, rendered into the stacks at deploy time. Authentik (2025.10+) runs without Redis/Valkey — cache, tasks, outpost & WebSocket all live in its Postgres (expect ~50% more PG connections); keep the compose stack Redis-free. Authentik's Postgres is the **shared database layer** (`roles/db/`, `postgres:18.6` on `backend_net`, `vault_db.yml`); per-service Postgres/Valkey sharing decisions for hms/productivity apps are documented in those roles.
- LGTM observability stack (`lgtm` tag; `lgtm_tasks.yml`, `templates/lgtm/`): single compose project `lgtm` with Grafana, Prometheus, Loki, Tempo, Pyroscope, Alloy + node_exporter. Grafana route is `chain-private@file` (allowlist + CrowdSec) with **app-level Authentik OAuth2** (`GF_AUTH_GENERIC_OAUTH_*`) reading client id/secret from `vault_lgtm.yml` — no forward-auth needed. `prometheus.`/`tempo.`/`pyroscope.` routes are `chain-private@file`; Loki has no UI so it is not exposed (Grafana datasource only). Prometheus scrapes directly: `traefik:9100` (metrics entrypoint), `crowdsec:6060` (enabled via `config.yaml.local` override), `node_exporter:9100`, `alloy:12345`. Alloy collects docker logs via `DOCKER_HOST=tcp://socket_proxy:2375` + host `/var/log` (ro) → Loki, and forwards OTLP traces → Tempo.
- Shared infra helpers live in `roles/_helpers/` (underscore prefix marks internal, non-entry files; never include from `main.yml`): `host_secrets/` — self-contained module for data-driven per-host encrypted vault provisioning, entry `host_secrets/main.yml` (params: `infra_host_secrets_component`, `infra_host_secrets_vault_file`, `infra_host_secrets_list` of `{var, type, length}`, where `type` is `base64`|`hex` and `length` is the bytes of entropy), internal files `_prereqs.yml` (control-node tool checks, e.g. openssl) and `_generate_one.yml` (per-host iteration, delegated to localhost); `deploy_compose_stack.yml` — renders `{{ default_app_config_root }}/<stack>/docker-compose.yml` (+ optional `infra_stack_subdirs`, `infra_stack_files` of `{src, dest, mode}`) and applies it via `docker_compose_v2`. The helpers are reachable from **every** role (infra, db, productivity, hms) through the `shared_helpers_dir` global var (`{{ playbook_dir }}/roles/_helpers`, defined in `group_vars/all/main.yml`), so they are defined once and never copied. All compose stacks (socket_proxy, traefik, crowdsec, authentik, lgtm, arcane, glance, dockhand, db — the latter as separate `postgres`/`valkey` stacks) deploy through the compose helper; new components needing per-host secrets must use `{{ shared_helpers_dir }}/host_secrets/main.yml` and any compose stack must use `{{ shared_helpers_dir }}/deploy_compose_stack.yml`.
- **Modular `_helpers/` layout**: every logical helper group becomes a subdirectory of `roles/_helpers/` containing a `main.yml` entry point plus `_`-prefixed internal files (e.g. `host_secrets/{main.yml,_prereqs.yml,_generate_one.yml}`). External callers include only the module's `main.yml`; internal files are never referenced outside their module. Apply the same structured, modular convention (self-contained module dir, `main.yml` entry, `_`-prefixed internals, explicit include-vars parameter contract) to all shared code in this project and future projects.
- Docker apps are rendered to `/home/<sys_user>/stacks/<app>/docker-compose.yml` and applied with `community.docker.docker_compose_v2` (project_src). Docker networks (owned by the `docker` role, tag `network`, var-driven via `docker_network_*` in `group_vars`): `ingress_net` (172.20.0.0/16, edge/inbound + Traefik routing), `backend_net` (172.21.0.0/16, `internal: true`, no egress), `egress_net` (172.23.0.0/16, outbound-only for internal services), `hms_net` (172.22.0.0/16), `macvlan_net` (real LAN subnet/gateway from vault via `vault_macvlan_*`). `backend_net` has no egress, so internal services needing internet (CrowdSec collections/CAPI, Authentik worker SMTP, Traefik for the CrowdSec bouncer plugin download) attach `egress_net` as well. Data roots in `host_vars` (`data_path`, `media_storage_root`, `downloads_storage_root`).
- TLS for Traefik uses Cloudflare DNS-01; ACME environment selectable via `infra_traefik_acme_env` (`production`/`staging`) in `roles/infra/defaults/main.yml`. Keep `staging` for validation runs.
- Security hardening (`roles/system/tasks/security.yml` — UFW, fail2ban, SSH key-only) is gated on `enable_security` / `enable_ssh_key_only`, which are `false` for `local_nodes` and `true` for `remote_nodes`. Don't enable blindly on the local node.

## Image version baseline

Authoritative image tag baseline for the whole project (validated stable set). Every compose template renders tags only through role-default vars (see Conventions); when touching an image, update its var to match this baseline unless deliberately upgrading. Not listed here: the CrowdSec bouncer is a Traefik plugin, not an image (`infra_traefik_crowdsec_plugin_version`).

| Component | Registry | Baseline tag |
|---|---|---|
| socket-proxy | ghcr | `ghcr.io/tecnativa/docker-socket-proxy:v0.5.0` |
| crowdsec | ghcr | `ghcr.io/crowdsecurity/crowdsec:v1.7.8` |
| traefik | dockerhub | `traefik:v3.7.10` |
| authentik-server | ghcr | `ghcr.io/goauthentik/server:2026.5.6` |
| authentik-proxy | ghcr | `ghcr.io/goauthentik/proxy:2026.5.6` |
| arcane | ghcr | `ghcr.io/getarcaneapp/manager:v2.8.0` |
| dockhand | dockerhub | `fnsys/dockhand:v1.0.42` |
| grafana | dockerhub | `grafana/grafana:13.1.3` |
| prometheus | ghcr | `ghcr.io/prometheus/prometheus:v3.13.2` |
| loki | dockerhub | `grafana/loki:3.7.6` |
| tempo | dockerhub | `grafana/tempo:3.0.3` |
| pyroscope | dockerhub | `grafana/pyroscope:2.2.1` |
| alloy | dockerhub | `grafana/alloy:v1.18.1` |
| node-exporter | ghcr | `ghcr.io/prometheus/node-exporter:v1.12.1` |
| glance | dockerhub | `glanceapp/glance:v0.8.5` |
| vaultwarden | ghcr | `ghcr.io/dani-garcia/vaultwarden:1.37.1` |
| netbird | ghcr | `ghcr.io/netbirdio/netbird:0.77.0` |
| pangolin | ghcr | `ghcr.io/fosrl/pangolin:1.21.1` |
| sub-store | dockerhub | `xream/sub-store:2.36.38` |
| netbox | ghcr | `ghcr.io/netbox-community/netbox:v4.6.8-5.0.2` |
| gitlab-ce | dockerhub | `gitlab/gitlab-ce:19.2.2-ce.0` |
| nextcloud-aio | ghcr | `ghcr.io/nextcloud-releases/all-in-one:20260805_083533` |
| immich-server | ghcr | `ghcr.io/immich-app/immich-server:v3.1.0` |
| immich-machine-learning | ghcr | `ghcr.io/immich-app/immich-machine-learning:v3.1.0` |
| immich-postgres | ghcr | `ghcr.io/immich-app/postgres:18-vectorchord1.1.1-pgvector0.8.5` |
| n8n | ghcr | `ghcr.io/n8n-io/n8n:2.35.3` |
| n8n-runners | ghcr | `ghcr.io/n8n-io/runners:2.35.3` |
| seerr | ghcr | `ghcr.io/seerr-team/seerr:v3.4.1` |
| radarr | ghcr | `ghcr.io/linuxserver/radarr:6.3.0.10514-ls313` |
| sonarr | ghcr | `ghcr.io/linuxserver/sonarr:4.0.19.2979-ls321` |
| whisparr | ghcr | `ghcr.io/hotio/whisparr:v3-3.1.0.2116` |
| lidarr | ghcr | `ghcr.io/linuxserver/lidarr:3.1.0.4875-ls39` |
| prowlarr | ghcr | `ghcr.io/linuxserver/prowlarr:2.5.2.5491-ls156` |
| bazarr | ghcr | `ghcr.io/linuxserver/bazarr:1.6.0` |
| recyclarr | ghcr | `ghcr.io/recyclarr/recyclarr:8.7.1` |
| cleanuparr | ghcr | `ghcr.io/cleanuparr/cleanuparr:2.10.5` |
| flaresolverr | ghcr | `ghcr.io/flaresolverr/flaresolverr:v3.5.0` |
| qbittorrent | ghcr | `ghcr.io/linuxserver/qbittorrent:5.2.3_v2.0.14-ls472` |
| sabnzbd | ghcr | `ghcr.io/linuxserver/sabnzbd:version-5.1.0` |
| jellyfin | ghcr | `ghcr.io/jellyfin/jellyfin:10.11.11` |
| audiobookshelf | ghcr | `ghcr.io/advplyr/audiobookshelf:2.36.0` |
| storyteller | gitlab | `registry.gitlab.com/storyteller-platform/storyteller:web-v2.14.20` |
| calibre-web-automated | ghcr | `ghcr.io/crocodilestick/calibre-web-automated:v4.0.6` |
| bindery | ghcr | `ghcr.io/vavallee/bindery:v1.31.0` |
| postgres | dockerhub | `postgres:18.6` |
| valkey | dockerhub | `valkey/valkey:9.1.1` |

## Conventions

- Real values are indirection through the vault: every real hostname/IP/secret lives in `inventory/group_vars/all/vault.yml`; plain committed vars (`group_vars/all/main.yml`, `hosts.yml`, `host_vars/*/main.yml`, role templates) only reference them via `{{ vault_* }}`. When adding a global var, mirror it in both files (and the `.example`).
- **Keep examples in sync**: gitignored files with committed `.example` counterparts (`vault.yml` ↔ `vault.yml.example`, `routers.yml.j2` ↔ `routers.yml.j2.example`) must have their example updated alongside any real-file change. Any new real value added to `vault.yml` must be registered in `vault.yml.example` as a redacted `CHANGE_ME_...` placeholder with a comment. Never commit real values into examples.
- **Never hardcode real IPs/hostnames**: inventory uses aliases (`local-node-01`); real hostnames/IPs only via `{{ vault_* }}` (e.g. `vault_hosts.<alias>.hostname`, `vault_openwrt_main_ip`). Templates (e.g. Traefik dynamic routers) must reference vault vars, not literal defaults.
- New components: add a `roles/<role>/tasks/<component>.yml` with a component tag, include it from `main.yml`, template files under `templates/<component>/`, and wire the role into `site.yml` (add the play with `tags: [<component>]`).
- Image versions: never hardcode tags in compose templates — every image flows through a role-default var (`infra_*_version`, `db_*_version`, etc.). The authoritative tag set is the **Image version baseline** table above (project-wide, validated stable); deviating means deliberately upgrading. When adding a component, register its image in the baseline table and its role-default version var.
- Task naming: every task `name:` carries a `[<Component>]` prefix matching the component/tag (e.g. `[CrowdSec]`, `[Docker]`, `[HostSecrets]` for shared helpers, `[Infra]` for `main.yml` include wrappers). Keeps `--list-tasks` output grouped, names globally unique, and logs greppable. Handler names are exempt (notify references stay stable).
- **Least privilege / minimal shell**: healthcheck probes (and any container command) must use the `CMD` exec form (JSON array) whenever no variable expansion is needed — e.g. `["CMD", "pg_isready", "-U", "postgres", "-d", "postgres"]`. Only fall back to `CMD-SHELL` (implicit `/bin/sh -c`) when expansion, pipes or redirection are genuinely required. Never start a shell just for a probe that the binary can run directly.
- **No secrets on the command line**: never pass secrets through `command:`/`args:` or as inline `--password`-style CLI values — they leak into `docker inspect`, process listings and compose files. Pass them via a rendered 0600 config file (e.g. `valkey.conf` with `requirepass`, mounted read-only) or a container env var. For CLI clients that need auth, prefer an env-var credential so the secret stays out of `argv` (e.g. the Valkey healthcheck uses `REDISCLI_AUTH="$${VALKEY_PASSWORD}" valkey-cli ping`, not `-a`). Compose `command:` should only name binaries/paths/flags, never embedded secret values.
- File endings: every YAML file (`*.yml`, `*.yaml`, YAML-content `.j2`, `.example`) ends with **exactly one trailing blank line** — the last content line is terminated by `\n` followed by one empty line, so the file's final bytes are `\n\n`. Never leave no blank line (`\n` only) and never add two or more. This satisfies ansible-lint's yamllint `new-line-at-end-of-file`/`empty-lines` rules (the repo `.yamllint` override allows `max-end: 1`; don't remove it).

> **Note (sanitization)**: This document intentionally retains some internal network
> information (e.g. Docker subnet ranges) as a build-time reference. Once the
> project is complete, sanitize all sensitive data in AGENTS.md (replace concrete
> ranges/IPs with placeholders) before any external publication.

