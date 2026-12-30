<div align="center">

# Docker Stack IaC

Ansible control node that deploys a Docker Compose application stack onto Debian hosts

One control node, many hosts, zero repeated setup

[![License](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
</div>

---

## Overview

- **Layered, idempotent deploy**: `ansible-playbook playbooks/bootstrap.yml` creates the `iac` automation account once per host, then `ansible-playbook playbooks/site.yml` drives the phases — Docker + networks, shared databases, edge infrastructure, productivity, developer tooling, media (HMS), backups, then the `users`/`sshd` hardening play.
- **Real-hostname inventory**: hosts are addressed by their real hostnames, but `inventory/hosts.yml` and every real `inventory/host_vars/<hostname>/` directory are local-only (gitignored), so the repository never leaks topology.
- **Control-node only**: the playbook is always driven from the control node and reaches every managed host over SSH — there is no on-box execution mode.
- **Supported platform**: Debian-family Linux (tested on Debian trixie). The preflight installs or upgrades the pinned Docker Engine + Compose v2 on Debian trixie (and fails fast with manual-install guidance on other distributions when Docker is absent or mismatched). Timezone detection and other cheap probes are kept portable, but non-Debian hosts are best-effort, not promised.
- **Self-service credentials**: leave a login-password variable empty and the project generates it once and writes it back into `vault.yml` (read it with `make print`); `make list` shows the deployed web UI URLs, usernames and password hints.

---

## Variables checklist (required to run)

Secrets live in `inventory/host_vars/<hostname>/vault.yml` (encrypted; schema in `inventory/host_vars/example/vault.yml.example`); every non-secret value — domains, contact emails, hostnames, URLs, paths, topology — lives in `main.yml` with its real value (nothing non-secret is mirrored through the vault). All Ansible-facing per-host variables live in `host_vars/<hostname>/main.yml` and `apps.yml` (templates in `inventory/host_vars/example/main.yml` and `apps.yml`); application-owned files such as Grafana dashboards and alert rules live under `inventory/host_vars/<hostname>/.config/<application>/` (one subdirectory per application, for example `.config/grafana/`; the hidden directory keeps Ansible from reading them as inventory variables). The project-owned baseline — engine range, identity wiring, derived storage paths/subnets, derived mirror prefixes and derived OIDC toggles — lives in the committed `inventory/group_vars/all/main.yml` (not user-maintained); shared image pins live in `playbooks/vars/versions.yml` / `roles/helpers/vars/main.yml`, and per-host `sshd`/network policy lives in the host template. `inventory/hosts.yml` and every real `host_vars/<hostname>/` directory are local-only (gitignored); only the `inventory/host_vars/example/`, `inventory/group_vars/all/` and the `*.yml.example` scaffolds are committed. The single vault holds what you set, what the control node generates and passes to the host, and the values a managed host returns (API tokens).

### Core (must fill)

| Variable | Purpose |
|---|---|
| `vault_user_iac_pam_password` / `users.iac.ssh.public_key` / `users.iac.ssh.private_key` | Steady-state `iac` automation account (name fixed, shared by every IaC tool); key-first, password generated into `vault.yml` only when no key is set (private key path explicit) |
| `vault_user_admin_pam_password` / `users.admin.username` / `users.admin.uid` / `users.admin.gid` | Human admin and shared data identity; expected from the host supply layer (proxmox-iac); creation is skipped when the account already exists |
| `vault_user_root_pam_password` / `users.root.ssh.public_key` / `users.root.ssh.private_key` | Fallback bootstrap identity (user is always root) |
| `vault_cloudflare_api_token` | Cloudflare DNS-01 token for automated TLS |

Non-secret per-host settings (data identity, base domain, LAN/NetBird topology, component switches, ...) live in `inventory/host_vars/<hostname>/main.yml` — see *Per-host settings* below.

The per-host management address is **not** a vault variable: it lives in the gitignored `inventory/hosts.yml` as `ansible_host` (the committed template carries the `CHANGE_ME_HOST_IP` placeholder), written by `make prep ... IP=<address>`.

### Login passwords (optional — empty = generated once and stored in `vault.yml`)

| Variable | Empty behavior |
|---|---|
| `vault_gitlab_root_password` | A random root password is generated once into `vault.yml` (written to `gitlab.rb` on the initial configuration) |
| `vault_netbox_superuser_password` | A random superuser password is generated on first boot |
| `vault_nextcloud_admin_password` | A random admin password is generated on first boot |
| `vault_obsidian_couchdb_password` | A random CouchDB admin password is generated on first boot |
| `vault_ntfy_admin_password` | A random admin password is generated on first boot |
| `vault_vaultwarden_admin_password` | A random admin-panel password is generated (hash is derived into `ADMIN_TOKEN`) |
| `vault_authentik_admin_password` | A random `akadmin` password is generated (only honored on a fresh Authentik database's first start) |

Grafana (admin/admin + forced change) needs no variable. Authentik's bootstrap token only authenticates the SSO-provisioning API and is not a login credential.

### Other manual secrets

| Variable | Purpose / empty behavior |
|---|---|
| `vault_netbird_setup_key` | NetBird mesh join credential (required to join) |
| `vault_gitlab_runner_token` | GitLab Runner authentication token from GitLab (`glrt-...`); required when `apps.dev.gitlab.runner_enable` is true |

### Per-host settings (`inventory/host_vars/<hostname>/main.yml`)

The single per-host file the user maintains; it overrides the committed baseline in `inventory/group_vars/all/`:

- `is_test_host` — test-purpose host: `make deploy`/`dry-run` without `HOST` skip it; an explicit `HOST=<name>` still deploys it.
- `system.timezone` — optional; empty resolves the host's IANA timezone once. Set to override the container `TZ`.
- `system.mirrors.apt` — optional Debian suite root (e.g. `https://mirrors.tuna.tsinghua.edu.cn/debian`); empty keeps the image's sources. The security suite derives from it, and the mirror replaces the host's distro source definitions (backed up once as `*.bak.bootstrap`).
- `system.mirrors.docker_ce` — optional Docker CE Debian apt repo root (e.g. `https://mirrors.tuna.tsinghua.edu.cn/docker-ce/linux/debian`); empty uses `https://download.docker.com/linux/debian` when the preflight installs the pinned Docker CE.
- `system.sshd` — SSH hardening (`permit_root_login`, `password_authentication`, `kbd_interactive_authentication`); applied with the `sshd` tag.
- `users.admin.username` / `users.admin.uid` / `users.admin.gid` — account name and shared data identity (derived as `data_user` / `data_puid` / `data_pgid`; must match the host account provisioned by the supply layer).
- `storage.data_path` / `storage.media_dir` / `storage.downloads_dir` / `storage.app_config_dir` — storage roots (full paths such as `media_storage_root` are derived in the committed `inventory/group_vars/all/main.yml`).
- `docker.networks` — the four bridge subnets (`ingress`, `backend`, `hms`, `egress`) plus `macvlan` (`subnet`, `gateway`, `parent`, `dns`); `docker.vm_swappiness` tunes host page reclaim; `docker.macvlan_isolation` enables the host-side macvlan isolation chain.
- `monitoring.enable` / `monitoring.node_exporter` — host-side node_exporter switch, listen address/port, collectors and extra CLI args.
- `hardware.gpu.enable` / `hardware.gpu.backend` — GPU acceleration switch and host backend (`auto|nvidia|amd|intel|none`); per-component overrides exist for multi-GPU hosts.
- `application.domain_name` / `application.app_admin_email` / `application.acme_email` — plaintext per-host values (the Cloudflare token stays in the vault); `application.sso_username` / `application.sso_email` identify the initial SSO admin; `application.grafana_file_provisioning_enable` controls Grafana file provisioning.
- `apps.backup.borgui` — the borg-ui backup scheme (the default repository and plan are provisioned through the borg-ui API; the UI is for additional repositories/plans and settings; the passphrase stays in the vault).
- `apps` — per-host optional component switches (template `host_vars/<hostname>/apps.yml`). Role fallbacks default a missing container entry to enabled; the committed example explicitly sets optional components `enabled: false`.

Application-owned per-host files live under `inventory/host_vars/<hostname>/.config/<application>/` (for example `.config/grafana/` for dashboards and alert rules, `.config/netbox/topology.yml` or its rendered `.j2` variant for the NetBox desired topology). The directory is hidden on purpose: Ansible's `host_vars` loader reads non-hidden files recursively as inventory variables, and `.config/` is excluded from YAML linting. Ansible variables stay at the host directory root (`main.yml`, `apps.yml`, `vault.yml`).
Move an older top-level `.grafana/` directory to `.config/grafana/` before deploying.

The SSH connection identities live under `users` in `inventory/host_vars/<hostname>/main.yml`; secrets stay in the per-host vault. `make deploy` (its bootstrap step) probes `[iac, root, admin]`, creates/repairs the `iac` automation account (unless already connected as it), creates/repairs the `admin` account only when it is absent (hosts provisioned by proxmox-iac already have it), and `root` always exists.

### Control-node prerequisites

- Ansible core within the supported range (pinned in `.tool-versions`, currently `>= 2.19, < 2.20`) with Python 3: install the pinned toolchain + collections with `make install` (or `mise install` for the toolchain alone). Any other install method (apt/pip/pipx) works too — the playbook preflight validates the engine.
- `openssl`; the vault password file `~/.config/projects/docker-stack-iac/ansible_vault_password`, auto-generated idempotently by `make prep` or any deploy target (required when the vault is encrypted).
- `sshpass` — only needed when bootstrapping with a password credential (key-only bootstrap does not need it); `make install` installs it (passwordless sudo, else rootless into `~/.local/bin`) and fails loudly when neither path works; the bootstrap run also fails fast with a hint if it is still missing.
- Keychain 3 — the control node's ssh-agent **fallback** (pinned zipapp), needed only when a private key has file permissions OpenSSH refuses (e.g. the WSL `/mnt/c` mount, mode 0777). `make install` downloads/verifies/installs it. Deploy/bootstrap connect directly with the key files and start the agent + load keys automatically only when such a permission problem is detected. Every SSH-consuming target runs through the shared `scripts/run-with-ssh-agent.sh`, which retries once on a refused-key failure.
- Connection credentials: an `iac`, `root` or `admin` identity (password or key; `admin` needs its password for sudo) to bootstrap with; the `iac` password is auto-generated if not supplied.
- Managed hosts: the preflight checks the pinned Docker Engine + Compose v2 and, on Debian trixie when `docker_auto_upgrade` is on, installs or upgrades them from the Docker CE repository (`system.mirrors.docker_ce` overrides the repo root; empty uses `https://download.docker.com/linux/debian`). A host outside Debian trixie must already run the pinned versions. Docker is also used at deploy time to derive Vaultwarden's Argon2id `ADMIN_TOKEN` and ntfy's bcrypt admin hash.

---

## Database & cache topology

The project provisions **shared** Postgres and Valkey once (Phase 3, `backend_net`, no egress), and each application either connects to them or brings its own storage.

| Component | Database | Cache / queue | Kind |
|---|---|---|---|
| Authentik | Shared Postgres (`postgres`) | — (runs without Redis) | external (shared) |
| NetBox | Shared Postgres | Shared Valkey (cache + RQ workers) | external (shared) |
| Shumoku | Own SQLite (`shumoku_data` volume) | — | self-contained |
| n8n | Shared Postgres | Shared Valkey | external (shared) |
| Nextcloud | Shared Postgres | Shared Valkey (memcache + file locking) | external (shared) |
| Seerr | Shared Postgres | — | external (shared) |
| Vaultwarden | Shared Postgres | — | external (shared) |
| Infisical | Shared Postgres | **own dedicated Redis** (in-stack) | external DB + self-contained Redis |
| GitLab | Bundled omnibus Postgres | — | self-contained |
| Obsidian (CouchDB) | Own CouchDB datastore | — | self-contained |
| ntfy | Own SQLite | — | self-contained |
| Grafana | Embedded SQLite (`grafana_data` volume) | — | self-contained |
| Immich | Dedicated vectorchord Postgres | — | self-contained (own Postgres) |
| Dispatcharr | Bundled Postgres | Bundled Redis (AIO image) | self-contained |
| qBittorrent, Sonarr, Radarr, Jellyfin, etc. | — | — | no database |

Shared credentials (`vault.yml`) are provisioned automatically per host; per-app roles/databases are created idempotently by the `db` role.

---

## Quick Start

Run `make help` for the public target list. A minimal first deployment:

### Step 1 — Prepare the control node

```bash
make install   # pinned toolchain, collections and control-node dependencies
```

The vault password file is created automatically by `make prep` and the deploy targets (not by `make install`).

Record the connection identities in `inventory/host_vars/<hostname>/main.yml`: key paths under `users.<id>.ssh.{public_key,private_key}` and the `admin` account name/uid/gid under `users.admin`; passwords live in the per-host vault (the `iac` account is key-first; its password is generated only when no key is set; `root` and `admin` ssh blocks are optional, and `admin` login requires `users.admin.ssh.private_key` and `vault_user_admin_pam_password` for password sudo).

### Step 2 — Scaffold the host, then configure the vault

```bash
make prep HOST=<hostname> IP=<management-ip>   # scaffolds host_vars/<host> (main.yml, apps.yml,
                                                 # encrypted vault.yml, .config/) and writes the
                                                 # inventory entry (IP omitted => CHANGE_ME_HOST_IP,
                                                 # rejected by the preflight)
make edit HOST=<hostname>  # fill the variables (vi)
```

`HOST` may be omitted on `prep`, `edit`, `view` and `print` when the inventory
holds exactly one host: the target resolves it from the inventory. An explicit
`HOST` always wins, and a multi-host inventory without `HOST` fails with the
list of choices instead of guessing.

Fill the core variables from the checklist with `make edit HOST=<hostname>` (it sorts the keys and refuses to overwrite secrets a deploy wrote while the editor was open). Login-password variables may be left empty — the deploy generates a value and writes it silently into `vault.yml` (read it with `make print HOST=<hostname>`; Grafana keeps its `admin`/`admin` default with forced change). The site preflight verifies that every managed host has a real `ansible_host` in `inventory/hosts.yml`; the `CHANGE_ME_HOST_IP` placeholder fails there — before any connection is attempted — and prints the `make prep ... IP=` command to run.

### Step 3 — Deploy

```bash
# One-shot: bootstrap the connection accounts, then run the full baseline
make deploy

# Focused run on one component (e.g. deploy only vaultwarden)
make deploy TAGS=vaultwarden

# Focused on one host (one literal host name)
make deploy HOST=<hostname> TAGS=vaultwarden

# Dry-run before touching a live host
make dry-run TAGS=<tag>
```

The preflight play validates the running ansible-core engine against the supported range; every managed host is then reached over SSH from the control node.

## Makefile Targets

`make` wraps the common workflows so the vault password is always in place first
(every deploy target ensures it). Run `make help` for the public target list
(below); internal and one-shot targets are hidden from it.

| Target | Purpose |
|---|---|
| `make install` | Install the pinned toolchain, collections and control-node dependencies (`sshpass`, Keychain 3); fails loudly if a dependency cannot be installed |
| `make prep` | Scaffold a host (vault password is generated automatically) |
| `make edit` / `make view` | Edit / view a host vault (`HOST=<hostname>` required when the inventory holds several hosts) |
| `make rotate [SECRET...] HOST=<hostname>` | Back up the vault under `backup/vaults/<hostname>/` and rotate only keys declared eligible in `rotate_policy.yml` (or just the named eligible ones), then deploy; `rotate: never` credentials are refused |
| `make set <VAULT>... HOST=<hostname>` | Replace one or more vault secrets from a hidden prompt, back up and atomically write the vault, then apply the deploy immediately; keys declared `set: manual` (including persistent state keys) are refused |
| `make deploy` | Bootstrap the accounts, then full baseline deploy; focused deploy via `TAGS=...`, e.g. `make deploy TAGS=traefik,postgres`; `HOST=<name>` targets a subset, e.g. `make deploy HOST=<hostname> TAGS=netbird`; clear the fact cache with `rm -rf .cache/facts` |
| `make list` | List the deployed web UI URLs, usernames and password hints (from the running stacks) |
| `make restore` | Restore named volumes + per-DB Postgres + GitLab from a borg-ui archive (`ARCHIVE=latest ONLY=<component\|db\|volume> PASSPHRASE=...`) |
| `make dry-run` | Dry-run `--check --diff` (optional `TAGS=...`; `HOST=<name>` targets one host) |
| `make print` | Print resolved per-host vars (`HOST=<hostname>`, includes decrypted vault values; `HOST` may be omitted when the inventory holds one host) |
| `make help` | Show the public target list |

App-scoped shell helpers live under `scripts/apps/` (`grafana.sh`, `bench.sh`,
`check-cadence.sh`); IPTV Python helpers (`iptv_names.py`, `stream_guard.py`,
`build_profile_channels.py`, ...) live under `scripts/`.

`lint` (`--syntax-check` + `ansible-lint` for every playbook, every
`inventory/knob_schema.yml` expression evaluated against the committed
`inventory/host_vars/example/main.yml` values, plus the example-knob audit) and
`test` (the unit suite under `tests/`) are **internal** targets invoked by CI;
they are hidden from `make help` but can be run directly.

Equivalent ad-hoc commands: connectivity `ansible docker_hosts -m ping`, tags
`ansible-playbook playbooks/site.yml --list-tags`, check mode
`ansible-playbook playbooks/site.yml --tags <tag> --check --diff`, cache/retry
cleanup `rm -rf .cache *.retry`.

## Post-deploy configuration

After the run, a user-overridable credential left empty is generated once and written silently into `vault.yml` under the same variable name (read it with `make print HOST=<hostname>`); `make list` shows every deployed web UI URL and login username. Exceptions: Grafana keeps `admin`/`admin` until the forced first-login change, and an empty Grafana admin variable keeps the Grafana default. Log in and change them:

| Component | First-login action |
|---|---|
| **GitLab** | Log in as `root` with `vault_gitlab_root_password` (generated once on first deploy); change it in the web UI. |
| **NetBox** | Log in as the configured `netbox_admin_username` (default `admin`) with `vault_netbox_superuser_password`; change it in the web UI. |
| **Shumoku** | Sign in with the single administrator password from `vault.yml` (`vault_shumoku_admin_password`); change it in the web UI. |
| **Nextcloud** | Log in as the configured `nextcloud_admin_username` (default `admin`) with `vault_nextcloud_admin_password`; change it in the web UI. |
| **Obsidian** | Use the `vault.yml` value with user `admin` (URI `https://obsidian.<domain>`) in the Self-hosted LiveSync plugin. |
| **ntfy** | Log in as `admin` with the `vault.yml` value, then mint access tokens for senders. |
| **Vaultwarden** | Use the `vault.yml` value at `https://vault.<domain>/admin` → Invite User; the first registered account becomes the owner. |
| **qBittorrent** | Log in as the configured `qbittorrent_webui_username` with `vault_qbittorrent_admin_password`. |
| **Grafana** | Default `admin`/`admin`; the UI forces a password change on first login, or use the configured admin login with `vault_grafana_admin_password`. |
| **Arcane** | Log in as the configured `arcane_admin_username` (default `arcane`) with `vault_arcane_admin_password`; change it in the web UI. |
| **Bindery** | Log in as the configured `bindery_cwa_admin_username`/`bindery_abs_admin_username` (default `admin`) with the matching `vault_bindery_*_admin_password`; the local login stays available alongside OIDC. |
| **Storyteller** | Log in as the configured `storyteller_admin_username` (default `admin`) with `vault_storyteller_admin_password`; the initial local admin is created on deploy while no users exist. |
| **Authentik** | Log in as `akadmin` with `vault_authentik_admin_password`; the bootstrap token is only the SSO-provisioning API credential. |
| **Infisical** | Log in as `application.app_admin_email` with `vault_infisical_admin_password` (bootstrapped on deploy). |
| **n8n** | Log in as `application.app_admin_email` with `vault_n8n_admin_password` (instance owner created on deploy). |

**Convention**: after changing any of these passwords in an app's UI, backfill the new value into the matching `vault_*_password`. A vault value is only auto-filled when empty, so an empty entry otherwise keeps the originally generated value.

After topology or variable changes, refresh facts with `ansible-playbook ... --flush-cache` (24h fact cache in `.cache/facts/`).

---

## Versioning & dependency updates

- Container image tags are pinned in role-internal `*_version` vars (`roles/<role>/vars/main.yml`, plus shared helper pins in `playbooks/vars/versions.yml` and `roles/helpers/vars/main.yml`) and kept current by Renovate (Mend GitHub App, `renovate.json`); each var carries a `# renovate:` annotation. Stateless/patch updates automerge, while stateful/migration-heavy components require manual review.
- `ansible-core`/`python`/`ansible-lint` (`.tool-versions`; `ansible-lint` via mise's pipx backend) are tracked the same way, as are the Galaxy collections (`requirements.yml`). Toolchain/CI updates are flagged `review-required`.
- Releases are cut by release-please from Conventional Commits on `main`; tags are `vX.Y.Z`.

---

## Notes

- Only Debian hosts are supported as managed nodes.
- Docker networks are provisioned by the `docker` role (tag `network`): `ingress_net`, `backend_net` (internal), `egress_net`, `hms_net`, and `macvlan_net` (only when `docker.networks.macvlan.subnet` is non-empty).
- SSH defaults (host-key checking enforced, pipelining, ControlPersist) are intentional — do not disable host-key checking.
- Per-host overrides for manual secrets go into `host_vars/<hostname>/vault.yml`.
- The shared database containers are `postgres` and `valkey` on `backend_net`; their data lives in the pinned `postgres_data` / `valkey_data` volumes.

---

## License

This project is licensed under MIT. See `LICENSE`.
