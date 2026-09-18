<div align="center">

# Ansible Docker Stack Deployer

[简体中文](README_zh.md) | English

Ansible control node that deploys a Docker Compose application stack onto Debian hosts

One control node, many hosts, zero repeated setup

[![License](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
</div>

---

## Overview

- **Layered, idempotent deploy**: a single `ansible-playbook site.yml` drives nine phases — system baseline, Docker + networks, shared databases, edge infrastructure, productivity, developer tooling, media (HMS), backups, and a final summary.
- **Real-hostname inventory**: hosts are addressed by their real hostnames, but `inventory/hosts.yml` and every real `inventory/host_vars/<hostname>/` directory are local-only (gitignored), so the repository never leaks topology.
- **Control-node only**: the playbook is always driven from the control node and reaches every managed host over SSH — there is no on-box execution mode.
- **Self-service credentials**: leave a login-password variable empty and the project auto-generates it, then prints it once in the Phase 9 summary.

---

## 1. Variables Checklist (required to run)

Everything below lives in `inventory/host_vars/<hostname>/vault.yml` (encrypted; schema in `inventory/host_vars/example/vault.yml.example`). Real IPs/hostnames are referenced only via `{{ vault_* }}`. All user-facing configuration lives in `host_vars/<hostname>/main.yml` (single per-host file; template in `inventory/host_vars/example/main.yml`); there is no `group_vars/all` — internal SSH key resolution lives in `group_vars/managed_nodes/ssh.yml` (not user-maintained). `inventory/hosts.yml` and every real `host_vars/<hostname>/` directory are local-only (gitignored); only the `inventory/host_vars/example/` and `inventory/hosts.yml.example` templates are committed. Role-generated secrets live in the auto-managed `vault_generated.yml` next to `vault.yml`.

### Core (must fill)

| Variable | Purpose |
|---|---|
| `vault_sys_user` / `vault_sys_puid` / `vault_sys_pgid` | Deployed service account and container PUID/PGID |
| `vault_become_pass` | Sudo password used by Ansible to elevate on the hosts |
| `vault_domain_name` | Base domain routed through Traefik |
| `vault_admin_email` | Let's Encrypt / ACME contact and admin email (required) |
| `vault_cloudflare_api_token` | Cloudflare DNS-01 token for automated TLS |
| `vault_hosts` | Inventory hostname → management IP + SSH public-key path |
| `vault_macvlan_subnet` / `vault_macvlan_gateway` | Physical LAN subnet/gateway for the macvlan network |
| `vault_rt_main_1_ip` / `vault_rt_ap_1_ip` / `vault_pve_prod_1_ip` | Core infrastructure IPs used by Traefik dynamic routers |

### Login passwords (optional — empty = auto-generated & printed in Phase 9)

| Variable | Empty behavior |
|---|---|
| `vault_gitlab_root_password` | GitLab auto-generates a random root password |
| `vault_netbox_superuser_password` | A random superuser password is generated on first boot |
| `vault_nextcloud_admin_password` | A random admin password is generated on first boot |
| `vault_opencloud_admin_password` | A random admin password is generated (only honored on first `opencloud init`) |
| `vault_obsidian_couchdb_password` | A random CouchDB admin password is generated on first boot |
| `vault_ntfy_admin_password` | A random admin password is generated on first boot |
| `vault_vaultwarden_admin_password` | A random admin-panel password is generated (hash is derived into `ADMIN_TOKEN`) |

Grafana (admin/admin + forced change) and Authentik (bootstrap-token initial-setup flow) are configured on first web login and need no variable.

### Other manual secrets

| Variable | Purpose / empty behavior |
|---|---|
| `vault_netbird_setup_key` (+ optional `vault_netbird_management_url`) | NetBird mesh join credentials (required to join) |
| `vault_borgmatic_local_repo` / `vault_borgmatic_ssh_repo` / `vault_borgmatic_ssh_key_path` | Backup repository targets; all empty = backup phase skipped |

### Per-host (`inventory/host_vars/<hostname>/main.yml`)

The single per-host file the user maintains. Shared defaults for all managed hosts live in `inventory/group_vars/managed_nodes/` and are overridden here per host (per-node settings are repeated per node — there is no `group_vars/all/main.yml`):

- `sys_timezone` — optional; the group default is UTC (`inventory/group_vars/managed_nodes/main.yml`).
- `sys_user` / `sys_puid` / `sys_pgid` — system identity.
- `data_path` / `media_dir` / `downloads_dir` / `app_config_dir` — storage roots: set the base path and directory names; full paths (`media_storage_root` etc.) are derived in `hosts.yml` `all.vars`.
- `enable_security` / `enable_ssh_key_only` — hardening posture, user-managed per host.
- SSH credentials — the explicit public-key path lives in the vault (`vault_hosts.<hostname>.ssh_pubkey_file`, referenced by `hosts.yml`; the private key is the same path minus `.pub`). `ssh_password` (optional) is a password fallback.
- `domain_name` / `admin_email` / `cloudflare_api_token` / `acme_email` — runtime aliases over the vault.
- `<role>_<component>_enabled` — optional component switches (default off).

### Control-node prerequisites

- Ansible core within the supported range (pinned in `mise.toml`, currently `>= 2.19, < 2.20`) with Python 3: install the pinned toolchain with `mise install` (or `make ans-deps-mise`). Any other install method (apt/pip/pipx) works too — the playbook preflight validates the engine. Then `ansible-galaxy install -r requirements.yml` (or `make ans-deps`).
- `openssl`; the vault password file `~/.config/projects/ansible-docker-stack-deployer/vault_pass`, auto-generated idempotently by `make ans-vault-init` (required when the vault is encrypted).
- One key pair per host: the control-node public-key path is recorded in the vault as `vault_hosts.<hostname>.ssh_pubkey_file` (the private key is the same path minus `.pub`).
- `docker` on each target host (also used at deploy time to derive Vaultwarden's Argon2id `ADMIN_TOKEN` and ntfy's bcrypt admin hash).

---

## 2. Database & Cache Topology

The project provisions **shared** Postgres and Valkey once (Phase 3, `backend_net`, no egress), and each application either connects to them or brings its own storage.

| Component | Database | Cache / queue | Kind |
|---|---|---|---|
| Authentik | Shared Postgres (`db_postgres`) | — (runs without Redis) | external (shared) |
| NetBox | Shared Postgres | Shared Valkey (cache + RQ workers) | external (shared) |
| n8n | Shared Postgres | Shared Valkey | external (shared) |
| Nextcloud | Shared Postgres | Shared Valkey (memcache + file locking) | external (shared) |
| Seerr | Shared Postgres | — | external (shared) |
| Vaultwarden | Shared Postgres | — | external (shared) |
| Infisical | Shared Postgres | **own dedicated Redis** (in-stack) | external DB + self-contained Redis |
| GitLab | Bundled omnibus Postgres | — | self-contained |
| OpenCloud | Embedded IDM (no shared DB) | — | self-contained |
| Obsidian (CouchDB) | Own CouchDB datastore | — | self-contained |
| ntfy | Own SQLite | — | self-contained |
| Grafana | Embedded SQLite (`grafana-data` volume) | — | self-contained |
| Immich | Dedicated vectorchord Postgres | — | self-contained (own Postgres) |
| Dispatcharr | Bundled Postgres | Bundled Redis (AIO image) | self-contained |
| qBittorrent, Sonarr, Radarr, Jellyfin, etc. | — | — | no database |

Shared credentials (`vault_generated.yml`) are provisioned automatically per host; per-app roles/databases are created idempotently by the `db` role.

---

## 3. Usage Flow

### Step 1 — Prepare the control node

```bash
make ans-deps
make ans-vault-init   # generates ~/.config/projects/ansible-docker-stack-deployer/vault_pass if missing
```

Record one key pair per managed host: set `vault_hosts.<hostname>.ssh_pubkey_file` in the per-host vault to the control-node path of its PUBLIC key (the private key is the same path minus `.pub`).

Create the inventory and the per-host directory from the committed templates (both the real `hosts.yml` and every real `host_vars/<hostname>/` directory are gitignored):

```bash
cp inventory/hosts.yml.example inventory/hosts.yml   # then edit the host name/IP
mkdir -p inventory/host_vars/<hostname>
cp inventory/host_vars/example/main.yml inventory/host_vars/<hostname>/main.yml
```

### Step 2 — Configure the encrypted vault

```bash
make ans-vault-new HOST=<hostname>   # creates the encrypted per-host vault from the example
make ans-vault-edit HOST=<hostname>  # fill the variables (vi)
```

Fill the core variables from the checklist (or edit directly with `ansible-vault edit inventory/host_vars/<hostname>/vault.yml`). Login-password variables may be left empty — the deploy auto-generates and prints them.

### Step 3 — Deploy

```bash
# Full baseline (phases 1–8) + Phase 9 credential summary
make ans-site

# Focused run on one component (e.g. deploy only vaultwarden)
make ans-tags TAGS=vaultwarden
ansible-playbook site.yml --tags vaultwarden --limit <hostname>

# Dry-run before touching a live host
make ans-check TAGS=<tag>
ansible-playbook site.yml --tags <tag> --check --diff
```

The preflight play validates the running ansible-core engine against the supported range; every managed host is then reached over SSH from the control node.

### Makefile targets

`make` wraps the common workflows so the vault password is always in place first (every deploy/lint target depends on `ans-vault-init`). Run `make help` for the full list:

| Target | Purpose |
|---|---|
| `ans-vault-init` / `new` / `edit` / `view` / `rekey` | Generate/migrate the vault password, create/edit/view per-host vaults, rotate the password |
| `ans-deps` | Install collections from `requirements.yml` |
| `ans-deps-mise` | Install the pinned control-node toolchain (`mise install`, `mise.toml`) |
| `ans-lint` | `--syntax-check site.yml` + `ansible-lint` |
| `ans-check` | Dry-run `--check --diff` (optional `TAGS=...`) |
| `ans-site` | Full baseline deploy (phases 1–9) |
| `ans-tags` | Focused deploy: `make ans-tags TAGS=traefik,postgres` |
| `ans-system` … `ans-backup` | Per-phase deploys (`--tags <phase>`) |
| `ans-creds` | Re-print Phase 9 auto-generated bootstrap credentials |
| `ans-flush` | Bypass the 24h fact cache (optional `TAGS=...`) |
| `ans-vars` | Print resolved per-host vars (`HOST=<hostname>`, includes decrypted vault values) |
| `ans-tags-list` | List all component tags from `roles` + `site.yml` |
| `ans-ping` | Connectivity check of `managed_nodes` |
| `clean` | Remove `.ansible_cache/` and `*.retry` |

### Step 4 — Post-execution configuration (printed / to do)

After the run, **Phase 9 prints any auto-generated credentials** in a copyable format. Then:

| Component | First-login action |
|---|---|
| **GitLab** | Log in as `root` with the printed/auto-generated password; change it in the web UI. |
| **NetBox** | Log in as `admin` with the printed password; change it in the web UI. |
| **Nextcloud** | Log in as `admin` with the printed password; change it in the web UI. |
| **OpenCloud** | Log in as `admin` with the printed password; it is only honored on first init, so change it in the UI. |
| **Obsidian** | Use the printed password with user `admin` (URI `https://obsidian.<domain>`) in the Self-hosted LiveSync plugin. |
| **ntfy** | Log in as `admin` with the printed password, then mint access tokens for senders. |
| **Vaultwarden** | Use the printed admin password at `https://vault.<domain>/admin` → Invite User; the first registered account becomes the owner. |
| **qBittorrent** | Log in with the printed WebUI password; change it in the web UI. |
| **Grafana** | Default `admin`/`admin`; the UI forces a password change on first login. |
| **Arcane** | Default `arcane`/`arcane-admin`; the UI forces a password change on first login. |
| **Authentik** | `akadmin` password is set via the initial-setup flow driven by the bootstrap token. |
| **Infisical** | Register the first admin in the web UI; the email verification code appears in `docker logs infisical` when SMTP is unset. |
| **n8n** | Create the first owner account via the web UI signup. |

After topology or variable changes, refresh facts with `ansible-playbook ... --flush-cache` (24h fact cache in `.ansible_cache/`).

---

## Versioning & dependency updates

- Container image tags are pinned in role-default `*_version` vars and kept current by Renovate (Mend GitHub App, `renovate.json`); each var carries a `# renovate:` annotation. Stateless/patch updates automerge, while stateful/migration-heavy components require manual review.
- `ansible-core`/`python` (`mise.toml`) and `ansible-lint` (`ci/requirements.txt`) are tracked the same way, as are the Galaxy collections (`requirements.yml`). Toolchain/CI updates are flagged `review-required`.
- Releases are cut by release-please from Conventional Commits on `main`; tags are `vX.Y.Z`.

---

## Notes

- Only Debian hosts are supported as managed nodes.
- Docker networks are provisioned by the `docker` role (tag `network`): `ingress_net`, `backend_net` (internal), `egress_net`, `hms_net`, `macvlan_net`.
- SSH hardening defaults (host key checking off, pipelining, ControlPersist) are intentional — do not "fix" them.
- Per-host overrides for manual secrets go into `host_vars/<hostname>/vault_*.yml` (auto-loaded once created).

---

## License

This project is licensed under MIT. See `LICENSE`.
