# AGENTS.md

Ansible control node for deploying Docker Compose application stacks onto managed Debian hosts. Managed hosts live in `inventory/hosts.yml` and change as needed — never hardcode specific host names, IPs, or group membership into docs, roles, or templates. Root playbook: `site.yml`. Not a git repo yet; be careful not to create one unintentionally.

## Secrets and local-only files (gitignored, present on disk)

- `inventory/hosts.yml` — real inventory with live IPs. Never echo/commit it. The committed counterpart is `inventory/hosts.yml.example`.
- `inventory/group_vars/all/vault.yml` — encrypted real secrets. Template: `vault.yml.example` (`sys_user`, PUID/PGID, become pass, domain, admin email, Cloudflare API token).
- `.ansible_cache/` — jsonfile fact cache (may contain host details).
- SSH keys the deploy expects, one per host: `~/.ssh/id_ed25519_<hostname>` (resolved via `ansible_ssh_private_key_file` in `group_vars/all/main.yml`; WSL-aware).
- Vault password file: `~/.ansible/vault_pass` (pointed to by `ansible.cfg`). Runs fail if the vault is encrypted and this is missing.

## Commands

- Install dependency collections (from `requirements.yml`): `ansible-galaxy install -r requirements.yml` (community.docker, community.general, ansible.posix).
- Deploy baseline: `ansible-playbook site.yml` — only wires the `system` and `docker` roles.
- Focused runs: `ansible-playbook site.yml --tags <tag>`. Tags map to role/component names (`system`, `docker`, `timezone`, `packages`, `security`, `firewall`, `init`, `install`, `config`, and infra component tags below).
- Before touching a live host, dry-run: `ansible-playbook site.yml --tags <tag> --check --diff`.
- After topology/variable changes, bypass the 24h jsonfile fact cache: `ansible-playbook ... --flush-cache` (gathering is `smart`, cache in `.ansible_cache/`).

## Important gotchas

- `inventory/unparsed_is_failed: true` and `retry_files_enabled: false` — inventory errors are fatal, no retry files.
- Playbooks run against a production box; always target specific groups/tags rather than `all` for non-baseline work.
- `remote_user` defaults to `root` in `ansible.cfg` but `ansible_user` comes from `{{ sys_user }}` (deployed service account with sudo). Plays set `become: true`; each `host_vars/*/main.yml` supplies `ansible_become_pass: "{{ vault_become_pass }}"`.
- SSH hardening defaults: host key checking off (`StrictHostKeyChecking=no`), pipelining on, ControlPersist 60s. Don't "fix" these.

## Role layout

- One subtask file per app/component under `roles/<role>/tasks/`; role `main.yml` includes them with a matching component tag.
- `roles/infra/tasks/main.yml` includes sub-files by tag: `socket_proxy`, `traefik`, `crowdsec`, `authentik`, `observability`, `glance`, `dockhand`, `arcane`. Not yet wired into `site.yml` — deploy sections still need to be added there. Infra runs require role context (templates resolve relative to the role), so drive them via a playbook, not by pointing at a tasks file directly.
- `roles/hms/` (arr stacks, downloaders, media_core) and `roles/productivity/` (gitlab, n8n, netbird, netbox, nextcloud, pangolin, sub_store, vaultwarden) plus several `infra` subfiles (`authentik_tasks`, `crowdsec_tasks`, `observability_tasks`) are empty scaffolds (0 bytes) — expected WIP; don't treat them as broken.
- Docker apps are rendered to `/home/<sys_user>/stacks/<app>/docker-compose.yml` and applied with `community.docker.docker_compose_v2` (project_src). Docker networks: `ingress_net` (172.20.0.0/16), `backend_net` (172.21.0.0/16), `macvlan_net` (198.18.10.0/24). Data roots in `host_vars` (`data_path`, `media_storage_root`, `downloads_storage_root`).
- TLS for Traefik uses Cloudflare DNS-01; ACME environment selectable via `infra_traefik_acme_env` (`production`/`staging`) in `roles/infra/defaults/main.yml`. Keep `staging` for validation runs.
- Security hardening (`roles/system/tasks/security.yml` — UFW, fail2ban, SSH key-only) is gated on `enable_security` / `enable_ssh_key_only`, which are `false` for `local_nodes` and `true` for `remote_nodes`. Don't enable blindly on the local node.

## Conventions

- Real values are indirection through the vault: plain vars in `group_vars/all/main.yml` are `{{ vault_* }}` references to the encrypted `vault.yml`. When adding a global var, mirror it in both files (and the `.example`).
- New components: add a `roles/<role>/tasks/<component>.yml` with a component tag, include it from `main.yml`, template files under `templates/<component>/`, and wire the role into `site.yml` (add the play with `tags: [<component>]`).