# AGENTS.md

Ansible control node for deploying Docker Compose application stacks onto managed Debian hosts. Managed hosts live in `inventory/hosts.yml` and change as needed — never hardcode specific host names, IPs, or group membership into docs, roles, or templates. Root playbook: `site.yml`.

Inventory uses **aliases** as inventory names (e.g. `local-node-01`); all real hostnames and internal IPs live only in the encrypted `inventory/group_vars/all/vault.yml` and are referenced via `{{ vault_* }}`. Never put a real hostname or internal IP into a committed file.

## Secrets and local-only files

- `inventory/group_vars/all/vault.yml` — **gitignored, never committed** (even encrypted) to eliminate brute-force risk. Encrypted real secrets: become pass, domain, admin email, Cloudflare token, host topology (`vault_hosts`), LAN macvlan subnet/gateway, core infra IPs. Schema reference: `inventory/group_vars/all/vault.yml.example` (redacted placeholders + usage instructions at top).
- `inventory/host_vars/*/vault_arcane.yml` — per-host generated Arcane secrets, gitignored via `**/vault*.yml`. Produced at deploy time by `roles/infra/tasks/arcane_tasks.yml`. Same pattern for `vault_crowdsec.yml` (bouncer API key, shared by LAPI `BOUNCER_KEY_traefik` + bouncer `CROWDSEC_BOUNCER_API_KEY`) and `vault_authentik.yml` (secret key, PG password, bootstrap token/password). All per-host vault files are auto-loaded by the inventory once created.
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
- Deploy baseline: `ansible-playbook site.yml` — runs Phase 1 (`system`), Phase 2 (`docker`, incl. networks), Phase 3 (`infra` stacks).
- Focused runs: `ansible-playbook site.yml --tags <tag>`. Tags map to role/component names (`system`, `docker`, `timezone`, `packages`, `security`, `firewall`, `init`, `install`, `config`, `network`, and infra component tags below).
- Before touching a live host, dry-run: `ansible-playbook site.yml --tags <tag> --check --diff`.
- After topology/variable changes, bypass the 24h jsonfile fact cache: `ansible-playbook ... --flush-cache` (gathering is `smart`, cache in `.ansible_cache/`).

## Important gotchas

- `inventory/unparsed_is_failed: true` and `retry_files_enabled: false` — inventory errors are fatal, no retry files.
- Playbooks run against a production box; always target specific groups/tags rather than `all` for non-baseline work.
- `remote_user` defaults to `root` in `ansible.cfg` but `ansible_user` comes from `{{ sys_user }}` (deployed service account with sudo). Plays set `become: true`; each `host_vars/*/main.yml` supplies `ansible_become_pass: "{{ vault_become_pass }}"`.
- SSH hardening defaults: host key checking off (`StrictHostKeyChecking=no`), pipelining on, ControlPersist 60s. Don't "fix" these.

## Role layout

- One subtask file per app/component under `roles/<role>/tasks/`; role `main.yml` includes them with a matching component tag.
- `roles/infra/tasks/main.yml` includes sub-files by tag: `socket_proxy`, `traefik`, `crowdsec`, `authentik`, `observability`, `glance`, `dockhand`, `arcane`. Wired into `site.yml` as Phase 3 (`tags: [infra]`). Infra runs require role context (templates resolve relative to the role), so drive them via a playbook, not by pointing at a tasks file directly.
- `roles/hms/` (arr stacks, downloaders, media_core) and `roles/productivity/` (gitlab, n8n, netbird, netbox, nextcloud, pangolin, sub_store, vaultwarden) plus the `infra` subfile `observability_tasks` are empty scaffolds (0 bytes) — expected WIP; don't treat them as broken.
- CrowdSec + Authentik: `roles/infra/tasks/crowdsec_tasks.yml` / `authentik_tasks.yml` deploy compose stacks whose service names MUST match the Traefik forwardAuth addresses in `middlewares.yml.j2` (`crowdsec_bouncer:8080`, `authentik_server:9000`). CrowdSec reads container logs via `DOCKER_HOST=tcp://socket_proxy:2375` (GET-only, no raw docker socket) plus host `/var/log/auth.log`; the bouncer key and all Authentik secrets are per-host encrypted vault files, rendered into the stacks at deploy time.
- Shared infra helpers (reuse instead of copy-paste): `control_node_prereqs.yml` — control-node tool checks (openssl); `host_secret_provisioning.yml` — data-driven per-host encrypted vault provisioning (params: `infra_host_secrets_component`, `infra_host_secrets_vault_file`, `infra_host_secrets_list` of `{var, cmd}`). Arcane/CrowdSec/Authentik all call these; new components needing per-host secrets must use `host_secret_provisioning.yml`.
- Docker apps are rendered to `/home/<sys_user>/stacks/<app>/docker-compose.yml` and applied with `community.docker.docker_compose_v2` (project_src). Docker networks (owned by the `docker` role, tag `network`, var-driven via `docker_network_*` in `group_vars`): `ingress_net` (172.20.0.0/16, edge/inbound + Traefik routing), `backend_net` (172.21.0.0/16, `internal: true`, no egress), `egress_net` (172.23.0.0/16, outbound-only for internal services), `hms_net` (172.22.0.0/16), `macvlan_net` (real LAN subnet/gateway from vault via `vault_macvlan_*`). `backend_net` has no egress, so internal services needing internet (CrowdSec collections/CAPI, Authentik worker SMTP) attach `egress_net` as well. Data roots in `host_vars` (`data_path`, `media_storage_root`, `downloads_storage_root`).
- TLS for Traefik uses Cloudflare DNS-01; ACME environment selectable via `infra_traefik_acme_env` (`production`/`staging`) in `roles/infra/defaults/main.yml`. Keep `staging` for validation runs.
- Security hardening (`roles/system/tasks/security.yml` — UFW, fail2ban, SSH key-only) is gated on `enable_security` / `enable_ssh_key_only`, which are `false` for `local_nodes` and `true` for `remote_nodes`. Don't enable blindly on the local node.

## Conventions

- Real values are indirection through the vault: every real hostname/IP/secret lives in `inventory/group_vars/all/vault.yml`; plain committed vars (`group_vars/all/main.yml`, `hosts.yml`, `host_vars/*/main.yml`, role templates) only reference them via `{{ vault_* }}`. When adding a global var, mirror it in both files (and the `.example`).
- **Keep examples in sync**: gitignored files with committed `.example` counterparts (`vault.yml` ↔ `vault.yml.example`, `routers.yml.j2` ↔ `routers.yml.j2.example`) must have their example updated alongside any real-file change. Any new real value added to `vault.yml` must be registered in `vault.yml.example` as a redacted `CHANGE_ME_...` placeholder with a comment. Never commit real values into examples.
- **Never hardcode real IPs/hostnames**: inventory uses aliases (`local-node-01`); real hostnames/IPs only via `{{ vault_* }}` (e.g. `vault_hosts.<alias>.hostname`, `vault_openwrt_main_ip`). Templates (e.g. Traefik dynamic routers) must reference vault vars, not literal defaults.
- New components: add a `roles/<role>/tasks/<component>.yml` with a component tag, include it from `main.yml`, template files under `templates/<component>/`, and wire the role into `site.yml` (add the play with `tags: [<component>]`).
- Image versions: never hardcode tags in compose templates — every image flows through an `infra_*_version` role-default var. Tiered defaults: security boundary (traefik/crowdsec/authentik) pinned or `latest`-until-validated-then-pinned, data stores pinned to major/minor, app images `latest`.

> **Note (sanitization)**: This document intentionally retains some internal network
> information (e.g. Docker subnet ranges) as a build-time reference. Once the
> project is complete, sanitize all sensitive data in AGENTS.md (replace concrete
> ranges/IPs with placeholders) before any external publication.