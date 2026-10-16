<div align="center">

# Ansible Docker Stack Deployer

[English](README.md) | [简体中文](README.zh-CN.md)

Ansible control node that deploys a Docker Compose application stack onto Debian hosts

One control node, many hosts, zero repeated setup

[![License](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
</div>

---

## Overview

- **Layered, idempotent deploy**: `ansible-playbook playbooks/bootstrap.yml` creates the `ansible` service account once per host, then `ansible-playbook playbooks/site.yml` drives the phases — Docker + networks, shared databases, edge infrastructure, productivity, developer tooling, media (HMS), backups, and a final summary.
- **Real-hostname inventory**: hosts are addressed by their real hostnames, but `inventory/hosts.yml` and every real `inventory/host_vars/<hostname>/` directory are local-only (gitignored), so the repository never leaks topology.
- **Control-node only**: the playbook is always driven from the control node and reaches every managed host over SSH — there is no on-box execution mode.
- **Supported platform**: Debian-family Linux (tested) with Docker Engine + Compose v2 preinstalled. Timezone detection and other cheap probes are kept portable, but non-Debian hosts are best-effort, not promised.
- **Self-service credentials**: leave a login-password variable empty and the project generates it once and writes it back into `vault.yml` (read it with `make print`); `make list` shows the deployed web UI URLs and login usernames.

---

## 1. Variables Checklist (required to run)

Everything below lives in `inventory/host_vars/<hostname>/vault.yml` (encrypted; schema in `inventory/host_vars/example/vault.yml.example`). Real IPs/hostnames are referenced only via `{{ vault_* }}`. All user-facing configuration lives in `host_vars/<hostname>/main.yml` (single per-host file; template in `inventory/host_vars/example/main.yml`); there is no `group_vars/all` — internal SSH connection options live in `group_vars/docker_hosts/main.yml` (not user-maintained). `inventory/hosts.yml` and every real `host_vars/<hostname>/` directory are local-only (gitignored); only the `inventory/host_vars/example/` and `inventory/hosts.yml.example` templates are committed. The single vault holds what you set, what the control node generates and passes to the host, and the values a managed host returns (API tokens).

### Core (must fill)

| Variable | Purpose |
|---|---|
| `vault_data_user` / `vault_data_puid` / `vault_data_pgid` | Shared data identity (app-data owner) and container PUID/PGID |
| `vault_host_ansible_user` / `vault_host_ansible_password` / `vault_host_ansible_ssh_pubkey_file` / `vault_host_ansible_ssh_privkey_file` | Steady-state `ansible` account; key-first, password generated into `vault.yml` only when no key is set (private key path explicit) |
| `vault_host_admin_user` / `vault_host_admin_password` / `vault_host_admin_ssh_pubkey_file` / `vault_host_admin_ssh_privkey_file` | Bootstrap identity probed after `ansible`, before `root`; created only when `host_admin_enabled` is set (always given a password) |
| `vault_host_root_password` / `vault_host_root_ssh_pubkey_file` / `vault_host_root_ssh_privkey_file` | Fallback bootstrap identity (user is always root) |
| `vault_acme_email` | ACME/Let's Encrypt contact email (cert expiry notices; not verified) |
| `vault_app_admin_email` | Email for the first admin of apps that provision one (e.g. `admin@<domain>`) |
| `vault_cloudflare_api_token` | Cloudflare DNS-01 token for automated TLS |
| `vault_traefik_dynamic_routers` | Non-Docker core-infra Traefik routers (list; internal hostnames + literal backend URLs) |

Per-host non-secret settings live in `inventory/host_vars/<host>/main.yml`: `domain_name`
(Traefik base domain), `docker_network_macvlan_subnet` / `_gateway` (empty = no macvlan
network) and `netbird_management_url` (empty = NetBird Cloud).

The per-host management address is **not** a vault variable: it lives in the gitignored `inventory/hosts.yml` as `ansible_host` (the committed template carries the `CHANGE_ME_HOST_IP` placeholder), written by `make host-init ... HOST_IP=<address>`.

### Login passwords (optional — empty = generated once and stored in `vault.yml`)

| Variable | Empty behavior |
|---|---|
| `vault_gitlab_root_password` | GitLab auto-generates a random root password |
| `vault_netbox_superuser_password` | A random superuser password is generated on first boot |
| `vault_nextcloud_admin_password` | A random admin password is generated on first boot |
| `vault_opencloud_admin_password` | A random admin password is generated (only honored on first `opencloud init`) |
| `vault_obsidian_couchdb_password` | A random CouchDB admin password is generated on first boot |
| `vault_ntfy_admin_password` | A random admin password is generated on first boot |
| `vault_vaultwarden_admin_password` | A random admin-panel password is generated (hash is derived into `ADMIN_TOKEN`) |
| `vault_authentik_admin_password` | A random `akadmin` password is generated (only honored on a fresh Authentik database's first start) |

Grafana (admin/admin + forced change) needs no variable. Authentik's bootstrap token only authenticates the SSO-provisioning API and is not a login credential.

### Other manual secrets

| Variable | Purpose / empty behavior |
|---|---|
| `vault_netbird_setup_key` | NetBird mesh join credential (required to join) |
| `vault_borgmatic_local_repo` / `vault_borgmatic_ssh_repo` / `vault_borgmatic_ssh_privkey_file` | Backup repository targets; all empty = backup phase skipped |

### Per-host (`inventory/host_vars/<hostname>/main.yml`)

The single per-host file the user maintains. Shared defaults for all managed hosts live in `inventory/group_vars/docker_hosts/` and are overridden here per host (per-node settings are repeated per node — there is no `group_vars/all/main.yml`):

- `timezone` — optional; empty (group default) resolves the host's IANA timezone once. Set to override the container `TZ` (and, when it differs, apply it to the host as an escape hatch).
- `data_user` / `data_puid` / `data_pgid` — shared data identity.
- `data_path` / `media_dir` / `downloads_dir` / `app_config_dir` — storage roots: set the base path and directory names; full paths (`media_storage_root` etc.) are derived in `hosts.yml` `all.vars`.
- Connection identities — `host_ssh_identities.{ansible,admin,root}` (each `user`/`password`/`privkey`/`pubkey`, aliases over the vault `vault_*`). `make host-bootstrap` probes `[ansible, admin, root]`; it creates/repairs `ansible` (unless already connected as it) and creates/authorizes `admin` when `host_admin_enabled` is set. `root` always exists.
- `hwaccel_enabled` / `hwaccel_backend` — GPU acceleration switch and host backend (`auto|nvidia|amd|intel`); per-component overrides exist for multi-GPU hosts.
- `domain_name` / `app_admin_email` / `acme_email` / `cloudflare_api_token` — runtime aliases over the vault.
- `<role>_<component>_enabled` — optional component switches (default off).

### Control-node prerequisites

- Ansible core within the supported range (pinned in `.tool-versions`, currently `>= 2.19, < 2.20`) with Python 3: install the pinned toolchain + collections with `make install` (or `mise install` for the toolchain alone). Any other install method (apt/pip/pipx) works too — the playbook preflight validates the engine.
- `openssl`; the vault password file `~/.config/projects/docker-stack-iac/ansible_vault_password`, auto-generated idempotently by `make vault-init` (required when the vault is encrypted).
- `sshpass` — only needed when bootstrapping with a password credential (key-only bootstrap does not need it); `make install` installs it (passwordless sudo, else rootless into `~/.local/bin`) and fails loudly when neither path works; the bootstrap run also fails fast with a hint if it is still missing.
- Keychain 3 — the control node's ssh-agent **fallback** (pinned zipapp), needed only when a private key has file permissions OpenSSH refuses (e.g. the WSL `/mnt/c` mount, mode 0777). `make install` downloads/verifies/installs it. Deploy/bootstrap connect directly with the key files and start the agent + load keys automatically only when such a permission problem is detected. Every SSH-consuming target runs through the shared `scripts/run-with-ssh-agent.sh`, which retries once on a refused-key failure.
- Connection credentials: an admin or root identity (password or key) to bootstrap with, and optionally an `ansible` key; the `ansible` password is auto-generated if not supplied.
- `docker` (Engine + Compose v2 plugin) on each target host — a prerequisite the preflight only checks, never installs (also used at deploy time to derive Vaultwarden's Argon2id `ADMIN_TOKEN` and ntfy's bcrypt admin hash).

---

## 2. Database & Cache Topology

The project provisions **shared** Postgres and Valkey once (Phase 3, `backend_net`, no egress), and each application either connects to them or brings its own storage.

| Component | Database | Cache / queue | Kind |
|---|---|---|---|
| Authentik | Shared Postgres (`postgres`) | — (runs without Redis) | external (shared) |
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
| Grafana | Embedded SQLite (`grafana_data` volume) | — | self-contained |
| Immich | Dedicated vectorchord Postgres | — | self-contained (own Postgres) |
| Dispatcharr | Bundled Postgres | Bundled Redis (AIO image) | self-contained |
| qBittorrent, Sonarr, Radarr, Jellyfin, etc. | — | — | no database |

Shared credentials (`vault.yml`) are provisioned automatically per host; per-app roles/databases are created idempotently by the `db` role.

---

## 3. Usage Flow

### Step 1 — Prepare the control node

```bash
make install
make vault-init   # generates ~/.config/projects/docker-stack-iac/ansible_vault_password if missing
```

Record the connection identities in the per-host vault: the `ansible` account (key-first; password generated only when no key is set) and a bootstrap identity (`vault_host_admin_*` preferred, `vault_host_root_*` fallback).

Create the inventory and the per-host directory from the committed templates (both the real `hosts.yml` and every real `host_vars/<hostname>/` directory are gitignored):

```bash
cp inventory/hosts.yml.example inventory/hosts.yml   # then edit the host name/IP
mkdir -p inventory/host_vars/<hostname>
cp inventory/host_vars/example/main.yml inventory/host_vars/<hostname>/main.yml
```

### Step 2 — Configure the encrypted vault

```bash
make host-init HOST=<hostname> HOST_IP=<management-ip>   # scaffolds host_vars/<host> comment-free from the
                                                 # example and writes the inventory entry (IP omitted
                                                 # => CHANGE_ME_HOST_IP, rejected by the preflight)
make vault-edit HOST=<hostname>  # fill the variables (vi)
```

Fill the core variables from the checklist (or edit directly with `ansible-vault edit inventory/host_vars/<hostname>/vault.yml`). Login-password variables may be left empty — the deploy auto-generates and prints them. The site preflight verifies that every managed host has a real `ansible_host` in `inventory/hosts.yml`; the `CHANGE_ME_HOST_IP` placeholder fails there — before any connection is attempted — and prints the `make host-init ... HOST_IP=` command to run.

### Step 3 — Deploy

```bash
# One-shot: bootstrap the connection accounts, then run the full baseline
make deploy

# Focused run on one component (e.g. deploy only vaultwarden)
make deploy TAGS=vaultwarden
ansible-playbook playbooks/site.yml --tags vaultwarden --limit <hostname>

# Bootstrap only (idempotent; when you don't want to run the site deploy)
make host-bootstrap

# Dry-run before touching a live host
make dry-run TAGS=<tag>
ansible-playbook playbooks/site.yml --tags <tag> --check --diff
```

The preflight play validates the running ansible-core engine against the supported range; every managed host is then reached over SSH from the control node.

### Makefile targets

`make` wraps the common workflows so the vault password is always in place first (every deploy target depends on `vault-init`). Run `make help` for the full list:

| Target | Purpose |
|---|---|
| `install` | Install the pinned toolchain, collections and control-node dependencies (`sshpass`, Keychain 3); fails loudly if a dependency cannot be installed |
| `vault-init` / `host-init` / `vault-edit` / `vault-view` | Generate the vault password, create/edit/view per-host vaults |
| `dry-run` | Dry-run `--check --diff` (optional `TAGS=...`) |
| `host-bootstrap` | Bootstrap only: create the `ansible`/`admin` accounts (`playbooks/bootstrap.yml`) |
| `deploy` | Bootstrap the accounts, then full baseline deploy; focused deploy via `TAGS=...`, e.g. `make deploy TAGS=traefik,postgres`; `FLUSH=1` to bypass the fact cache |
| `list` | List the deployed web UI URLs and login usernames (from the running stacks) |
| `print` | Print resolved per-host vars (`HOST=<hostname>`, includes decrypted vault values) |
| `bench` | Benchmark GPU paths of the hwaccel containers (opt-in, serial) |

`lint` (`--syntax-check` + `ansible-lint` all playbooks) is an **internal** target
invoked by CI; it is intentionally hidden from `make help`, but developers can
still run it.

For the removed convenience targets, use the underlying Ansible commands directly: connectivity is `ansible docker_hosts -m ping`, component tags are `ansible-playbook playbooks/site.yml --list-tags`, and the local cache/retry files are removed by hand (`rm -rf .cache *.retry`).

### Step 4 — Post-execution configuration (printed / to do)

After the run, a user-overridable credential left empty is generated once and written back into `vault.yml` under the same variable name (read it with `make print HOST=<hostname>`); `make list` shows every deployed web UI URL and login username. The one native first-boot credential is not in the vault (GitLab writes `/etc/gitlab/initial_root_password`). Log in and change them:

| Component | First-login action |
|---|---|
| **GitLab** | Log in as `root` with the `vault.yml` value (or `vault_gitlab_root_password`); change it in the web UI. |
| **NetBox** | Log in as `admin` with the `vault.yml` value; change it in the web UI. |
| **Nextcloud** | Log in as `admin` with the `vault.yml` value; change it in the web UI. |
| **OpenCloud** | Log in as `admin` with the `vault.yml` value; it is only honored on first init, so change it in the UI. |
| **Obsidian** | Use the `vault.yml` value with user `admin` (URI `https://obsidian.<domain>`) in the Self-hosted LiveSync plugin. |
| **ntfy** | Log in as `admin` with the `vault.yml` value, then mint access tokens for senders. |
| **Vaultwarden** | Use the `vault.yml` value at `https://vault.<domain>/admin` → Invite User; the first registered account becomes the owner. |
| **qBittorrent** | Log in as `admin` with the `vault.yml` value (`vault_qbittorrent_admin_password`). |
| **Grafana** | Default `admin`/`admin`; the UI forces a password change on first login. |
| **Arcane** | Default `arcane`/`arcane-admin`; the UI forces a password change on first login. |
| **Authentik** | Log in as `akadmin` with `vault_authentik_admin_password` (or the `vault.yml` value); the bootstrap token is only the SSO-provisioning API credential. |

**Convention**: after changing any of these passwords in an app's UI, backfill the new value into the matching `vault_*_password`. The persisted auto-generated file is never overwritten, so an empty entry keeps reporting the original (stale) value.
| **Infisical** | Register the first admin in the web UI; the email verification code appears in `docker logs infisical` when SMTP is unset. |
| **n8n** | Create the first owner account via the web UI signup. |

After topology or variable changes, refresh facts with `ansible-playbook ... --flush-cache` (24h fact cache in `.cache/facts/`).

---

## Versioning & dependency updates

- Container image tags are pinned in role-default `*_version` vars and kept current by Renovate (Mend GitHub App, `renovate.json`); each var carries a `# renovate:` annotation. Stateless/patch updates automerge, while stateful/migration-heavy components require manual review.
- `ansible-core`/`python`/`ansible-lint` (`.tool-versions`; `ansible-lint` via mise's pipx backend) are tracked the same way, as are the Galaxy collections (`requirements.yml`). Toolchain/CI updates are flagged `review-required`.
- Releases are cut by release-please from Conventional Commits on `main`; tags are `vX.Y.Z`.

---

## Notes

- Only Debian hosts are supported as managed nodes.
- Docker networks are provisioned by the `docker` role (tag `network`): `ingress_net`, `backend_net` (internal), `egress_net`, `hms_net`, `macvlan_net`.
- SSH hardening defaults (host key checking off, pipelining, ControlPersist) are intentional — do not "fix" them.
- Per-host overrides for manual secrets go into `host_vars/<hostname>/vault_*.yml` (auto-loaded once created).
- The shared database containers are `postgres` and `valkey` on `backend_net`. When upgrading from a release that named them `db_postgres`/`db_valkey`, remove the orphaned old containers once after the first deploy (`docker rm -f db_postgres db_valkey`); the pinned `postgres_data`/`valkey_data` volumes are reused, so no data is lost.

---

## License

This project is licensed under MIT. See `LICENSE`.
