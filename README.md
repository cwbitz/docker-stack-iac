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
- **Alias-only inventory**: hosts are addressed by aliases; real hostnames/IPs live only in the encrypted vault, so the repository never leaks topology.
- **Single-box friendly**: deploy each node on the box itself (`--limit local_host`) or manage it over SSH from a control node; the playbook auto-detects which mode applies.
- **Self-service credentials**: leave a login-password variable empty and the project auto-generates it, then prints it once in the Phase 9 summary.

---

## 1. Variables Checklist (required to run)

Everything below lives in `inventory/host_vars/<alias>/vault.yml` (encrypted; schema in `inventory/host_vars/vault.yml.example`). Real hostnames/IPs are referenced only via `{{ vault_* }}`. All user-facing configuration lives in `host_vars/<alias>/main.yml` (single per-host file); there is no `group_vars/all` — internal SSH key resolution lives in `group_vars/managed_nodes/ssh.yml` (not user-maintained).

### Core (must fill)

| Variable | Purpose |
|---|---|
| `vault_sys_user` / `vault_sys_puid` / `vault_sys_pgid` | Deployed service account and container PUID/PGID |
| `vault_become_pass` | Sudo password used by Ansible to elevate on the hosts |
| `vault_domain_name` | Base domain routed through Traefik |
| `vault_admin_email` | Let's Encrypt / ACME contact and admin email (required) |
| `vault_cloudflare_api_token` | Cloudflare DNS-01 token for automated TLS |
| `vault_hosts` | Inventory aliases → real hostname + management IP |
| `vault_macvlan_subnet` / `vault_macvlan_gateway` | Physical LAN subnet/gateway for the macvlan network |
| `vault_openwrt_main_ip` / `vault_openwrt_bypass_ip` / `vault_home_pve1_ip` | Core infrastructure IPs used by Traefik dynamic routers |

### Login passwords (optional — empty = auto-generated & printed in Phase 9)

| Variable | Empty behavior |
|---|---|
| `vault_gitlab_root_password` | GitLab auto-generates a random root password |
| `vault_netbox_superuser_password` | A random superuser password is generated on first boot |
| `vault_nextcloud_admin_password` | A random admin password is generated on first boot |
| `vault_vaultwarden_admin_password` | A random admin-panel password is generated (hash is derived into `ADMIN_TOKEN`) |

Grafana (admin/admin + forced change) and Authentik (bootstrap-token initial-setup flow) are configured on first web login and need no variable.

### Other manual secrets

| Variable | Purpose / empty behavior |
|---|---|
| `vault_netbird_setup_key` (+ optional `vault_netbird_management_url`) | NetBird mesh join credentials (required to join) |
| `vault_borgmatic_local_repo` / `vault_borgmatic_ssh_repo` / `vault_borgmatic_ssh_key_path` | Backup repository targets; all empty = backup phase skipped |

### Per-host (`inventory/host_vars/<alias>/main.yml`)

The single per-host file the user maintains. It holds both per-node settings and the shared values (repeated per node — there is no `group_vars/all/main.yml` anymore):

- `sys_timezone` / `sys_user` / `sys_puid` / `sys_pgid` — system identity.
- `data_path` / `media_dir` / `downloads_dir` / `app_config_dir` — storage roots: set the base path and directory names; full paths (`media_storage_root` etc.) are derived in `hosts.yml` `all.vars`.
- `enable_security` / `enable_ssh_key_only` — hardening posture, user-managed per host.
- `ssh_key_name` (or `ssh_key_file` / `ssh_password`) — SSH credential resolution.
- `domain_name` / `admin_email` / `cloudflare_api_token` / `acme_email` — runtime aliases over the vault.
- `<role>_<component>_enabled` — optional component switches (default off).

### Control-node prerequisites

- Ansible core within the supported range (pinned in `mise.toml`, currently `>= 2.19, < 2.20`) with Python 3: install the pinned toolchain with `mise install` (or `make ans-deps-mise`). Any other install method (apt/pip/pipx) works too — the playbook preflight validates the engine. Then `ansible-galaxy install -r requirements.yml` (or `make ans-deps`).
- `openssl`; the vault password file `~/.config/projects/ansible-docker-stack-deployer/vault_pass`, auto-generated idempotently by `make ans-vault-init` (required when the vault is encrypted).
- One SSH private key per host (`~/.ssh/id_ed25519_<hostname>`; the prefix and name may also be joined by `.` or `-`).
- `docker` on each target host (also used at deploy time to derive Vaultwarden's Argon2id `ADMIN_TOKEN`).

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
| Grafana | Embedded SQLite (`grafana-data` volume) | — | self-contained |
| Immich | Dedicated vectorchord Postgres | — | self-contained (own Postgres) |
| Dispatcharr | Bundled Postgres | Bundled Redis (AIO image) | self-contained |
| qBittorrent, Sonarr, Radarr, Jellyfin, etc. | — | — | no database |

Shared credentials (`vault_db.yml`) are provisioned automatically per host; per-app roles/databases are created idempotently by the `db` role.

---

## 3. Usage Flow

### Step 1 — Prepare the control node

```bash
make ans-deps
make ans-vault-init   # generates ~/.config/projects/ansible-docker-stack-deployer/vault_pass if missing
```

Install one SSH private key per managed host at `~/.ssh/id_ed25519_<real-hostname>` (the key-type prefix and the name may also be joined by `.` or `-`).

### Step 2 — Configure the encrypted vault

```bash
make ans-vault-new HOST=<alias>   # creates the encrypted per-host vault from the example
make ans-vault-edit HOST=<alias>  # fill the variables (vi)
```

Fill the core variables from the checklist (or edit directly with `ansible-vault edit inventory/host_vars/<alias>/vault.yml`). Login-password variables may be left empty — the deploy auto-generates and prints them.

### Step 3 — Deploy

```bash
# Full baseline (phases 1–8) + Phase 9 credential summary
make ans-site

# Single-box: run the playbook ON the target host itself
ansible-playbook site.yml --limit local_host

# Focused run on one component (e.g. deploy only vaultwarden)
make ans-tags TAGS=vaultwarden
ansible-playbook site.yml --tags vaultwarden --limit <deploy-host>

# Dry-run before touching a live host
make ans-check TAGS=<tag>
ansible-playbook site.yml --tags <tag> --check --diff
```

The preflight play (Phase 0) detects the machine's LAN IP, switches the matched managed host to the local connection, and pauses when it would deploy the control node itself or target the same node twice.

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
| `ans-vars` | Print resolved per-host vars (`HOST=<alias>`, includes decrypted vault values) |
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
- Per-host overrides for manual secrets go into `host_vars/<alias>/vault_*.yml` (auto-loaded once created).

---

## License

This project is licensed under MIT. See `LICENSE`.

