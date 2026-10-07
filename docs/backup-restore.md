# Backup & Restore Runbook

This runbook covers the two backup backends this project can run, how each
component's state is made consistent, and how to verify and restore.

> The host-level `borgmatic` scheme is the default. `borg-ui` is an optional panel
> deployed for evaluation; it runs its own scheduler and must not target the same
> Borg repository as `borgmatic`.

## 1. Backup backends

| Backend | Role | Scheduler | DB handling | UI |
|---|---|---|---|---|
| borgmatic | `roles/backup` | host systemd timer | borgmatic postgresql hook + host staging (SQLite `.backup`, quiesce) | none |
| borg-ui | `roles/infra/tasks/borgui_tasks.yml` | borg-ui internal scheduler | borg-ui Database sources / Docker hook scripts | web panel |

Data layer contract (documented in `AGENTS.md`): **DB-class state prefers a named
volume, not a bind**, so the backup scheme can address it uniformly. `ntfy_data`
is a plain named volume; `obsidian_data` is a bind-backed named volume (bytes
stay on the data disk at `data_path/obsidian`).

## 2. Consistency model (`dump_modes`)

The canonical, internal per-component map lives at
`roles/helpers/vars/dump_modes.yml`. Both backends render their actions from it.
Values:

- `db: hook` – database-native logical dump (`pg_dump`) over the network.
- `db: api` – SQLite Online Backup API (`sqlite3 ".backup"`), safe on a live file.
- `db: quiesce` – stop the container, copy its static state, start it again.
- `db: native` – the app's own consistent backup (GitLab `gitlab-backup`).
- `db: none` – not backed up (regenerable / no persistence).
- `cache: snapshot | quiesce | none` – Redis/Valkey-class state.

| Component | Mode | Artifact |
|---|---|---|
| shared Postgres (`db_postgres`) | hook | `postgresql_databases` `all`, `format: custom` |
| Immich Postgres (`immich_postgres`) | hook | `pg_dump` of the `immich` DB |
| Remnawave Postgres (`remnawave-db`) | hook | `pg_dump` of the `postgres` DB |
| Apps on shared Postgres (authentik, netbox, vaultwarden, n8n, nextcloud, infisical, seerr) | hook (covered by `all`) | – |
| GitLab | native | `gitlab-backup create` + `/etc/gitlab` |
| SQLite apps + `ntfy` | api | `<volume>.tar.gz` with `.backup`-consistent DBs |
| `dispatcharr`, `opencloud`, `obsidian`, `qbittorrent`, `sabnzbd` | quiesce | `<volume>.tar.gz` |
| `infisical_redis` | cache quiesce | `infisical_redis_data.tar.gz` |
| `db_valkey`, `immich_redis`, `remnawave_redis` | none | not backed up (cache / no persistence) |

The host staging scripts are rendered from this map: `stage-backup-volumes.sh`
(quiesce + orchestration) and `backup-sqlite-volume.sh` (per-volume SQLite
`.backup`). The `.backup` helper installs `sqlite` in a throwaway alpine
container (needs egress) and runs the Online Backup API against the **live**
database file, which is consistent even while the owner runs.

## 3. Critical secrets (offline custody)

The Borg repository is `repokey-blake2`: the (passphrase-encrypted) key lives in
the repository `config`, so restoring needs **only the repository plus the
passphrase**. There is deliberately **no separate `borg key export` task**.

Operators MUST keep an offline copy of:

- `~/.config/projects/docker-stack-iac/ansible_vault_password` (the vault root of trust)
- each `inventory/host_vars/<host>/vault.yml` (holds `vault_borgmatic_repo_passphrase`,
  the Borg repository passphrase; the whole `inventory/` directory)

Neither is inside the Borg backup. Without them the repository cannot be
decrypted and the host cannot be reprovisioned.

## 4. Restore

1. Provision the host (`make deploy TAGS=docker,timezone` at minimum) so the
   Docker networks and stack directories exist.
2. Make the repository and passphrase available (`vault_borgmatic_repo_passphrase`).
3. Verify the repository **before** restoring:
   ```bash
   docker exec borgmatic borg check --repository-only /mnt/borg
   docker exec borgmatic borg check --archives-only /mnt/borg
   # full data verification (slow):
   docker exec borgmatic borg check --verify-data /mnt/borg
   ```
4. Recover the borgmatic config if lost:
   `docker exec borgmatic borgmatic config bootstrap` (or restore `config.yaml`).
5. Restore named volumes: extract each `<volume>.tar.gz` from the archive and load
   it with a throwaway container:
   ```bash
   docker run --rm -v <volume>:/v -v /path/to/extracted:/in alpine \
     tar xzf /in/<volume>.tar.gz -C /v
   ```
   For SQLite-bearing volumes, the archive already contains consistent databases.
6. Restore databases:
   ```bash
   docker exec borgmatic borgmatic restore --archive latest --database all
   ```
   (per-server dumps are all in the archive; `--database <name>` restores one).
7. GitLab: place `gitlab-backups.tar.gz` under the container's
   `/var/opt/gitlab/backups`, restore `/etc/gitlab` (including
   `gitlab-secrets.json`), then run `gitlab-backup restore`.
8. Start the stacks and verify each UI (`make list`).

## 5. Append-only remote (ransomware / tamper resistance)

Append-only is enforced **server-side** on the repository host, not in
`config.yaml`. On an SSH repository host, restrict the Borg key in
`~/.ssh/authorized_keys`:

```
command="borg serve --append-only --restrict-to-path /srv/borg",restrict ssh-ed25519 AAAA...
```

For object storage, enable versioning / object lock. Do this only on the remote
target; the local repository (if any) is not append-only.

## 6. Benchmark: borgmatic vs borg-ui

Run both backends against **separate repositories**. Never run their schedulers
against the same repository concurrently (Borg locks will conflict).

Capability checks (per backend):

- every configured database appears in the archive (`borgmatic list` /
  borg-ui archive browse);
- a restore drill to a scratch database succeeds and row counts match;
- write continuously during the backup, then restore and verify no corruption;
- `borg check --verify-data` passes.

Performance capture (same host, same dataset, cold then warm):

```bash
# scheme A
time /usr/local/bin/stage-backup-volumes.sh
time docker exec borgmatic borgmatic --verbosity 1 --stats
docker exec borgmatic borg info --stats <repo>
docker exec borgmatic borgmatic check

# scheme C
# trigger a Backup Plan from the borg-ui UI; read the job duration/logs and
# compare the same `borg info --stats` metrics for its repository.
```

Report wall time (full + incremental), deduplicated size and dedup ratio
(`borg info`), restore time, and peak container CPU/RAM (e.g. `docker stats`).

## 7. borg-ui API automation

`roles/backup/tasks/borgui_api.yml` drives the borg-ui REST API (there is no
Ansible module) to create the repository + backup plan idempotently and
optionally run it. Enabled per host with `borgui_api_configure: true`; knobs
(role defaults in `roles/backup/defaults/main.yml`, overridable in
`host_vars/<host>/main.yml`): `borgui_api_base_url`, `borgui_api_repo_name`,
`borgui_api_repo_path`, `borgui_api_source_dirs`, `borgui_api_plan_name`,
`borgui_api_schedule_enabled`, `borgui_api_cron`, `borgui_api_run_after_configure`.
The repo passphrase is generated into `vault.yml` as
`vault_borgui_repo_passphrase`.

API gotchas found while building this:

- Collection/detail endpoints require a **trailing slash** (`/api/repositories/`,
  `/api/backup-plans/`); the version without it 404s.
- A backup-plan's `repositories[]` item requires `execution_order`.
- List responses are wrapped (`{repositories:[...]}`, `{backup_plans:[...]}`),
  and the archive/contents endpoints take the repository **path** as the
  `repository` query parameter.

## 7b. Layout, decoupling, per-DB dumps, restore helper

Host layout (single root, one dir per concern):

- `{{ data_path }}/backups/staging` — **artifacts**: staged volume tarballs + GitLab (borg-ui: `/staging`, read-only)
- `{{ data_path }}/backups/dumps` — **artifacts**: per-DB Postgres dumps (borg-ui: `/dumps`, read-only)
- `{{ data_path }}/backups/borgmatic/<host>` — borgmatic **repository** (container `/mnt/borg`)
- `{{ data_path }}/backups/borgui/<host>` — borg-ui **repository** (borg-ui: `/borgui/<host>`)
- `{{ data_path }}/backups/restore` — **transient** restore extraction (borg-ui: `/restore`; borgmatic extracts to `/tmp` then copies here)

`staging`/`dumps` are the raw, already-restorable artifacts; `borgmatic/<host>`
and `borgui/<host>` are the encrypted/compressed Borg repositories — restoring
decrypts+extracts a repository back into the same kind of artifacts. In the
borg-ui file browser, entries tagged `[Host]` (`staging`, `dumps`, `repository`,
`work`) are these mounts; every other entry (`backups`, `app`, `bin`, ...) is the
borg-ui **container image's own** filesystem and is not our data (the empty
`/backups` you may see is the image's, not our root).

Staging is **backend-agnostic** (`backup_needs_staging = borgmatic_enabled or
borgui_enabled`), deployed from `tasks/main.yml` and run by the
`backup-staging.timer` unit (which also triggers borgmatic when enabled). borg-ui
therefore no longer depends on borgmatic being on. All staging vars are
domain-level (`backup_staging_dir`, `backup_dumps_dir`, `backup_sqlite_helper`,
`backup_named_volumes`); the volume list and `dump_modes` live in
`roles/helpers/vars/dump_modes.yml`.

Postgres is dumped **per-DB** for BOTH backends (borgmatic `postgresql_databases`
lists each shared DB; the host dump script writes each `<server>-<db>.dump` plus a
`db_postgres-globals.sql`). Per-DB dumps give single-DB granularity: restore one
with `make restore ... ONLY=<db>` (or `pg_restore` the dump directly). NOTE:
borgmatic's own `restore --database <name>` needs `--original-port <port>`
(borgmatic otherwise builds the request with `port=None` against an archive dump
at `port=5432` and reports it missing) — see the gotcha in §8.

**borg-ui independence**: borg-ui consumes the backend-agnostic host
staging/dumps (`/staging` + `/dumps`); no extra privilege. The alternative where
borg-ui runs its own dump via a Docker hook was rejected: it needs the `docker`
CLI in its container, but the packages API install fails because the container
runs non-root (`/var/lib/apt/lists/partial: Permission denied`), and running it
root/privileged would break the `no-new-privileges` non-root model.

**borg-ui cache**: in-process (no external dependency). It was measured against
the shared Valkey on the same repo (N=3): valkey 0.34 s / 165 MiB vs memory
0.35 s / 160 MiB — equivalent, so the in-process cache is used and borg-ui has no
`db_valkey` dependency.

**Modular restore helper** (`playbooks/restore.yml`, `make restore`): extracts
with each backend's own container, then restores named volumes + Postgres DBs +
GitLab, driven by `backup_named_volumes` + `dump_modes` (no hardcoded lists) and
started with the rendered stacks. Fine-grained via `ONLY=<component|db|volume>`.
`BACKUP_BACKEND` is optional: auto-selected when exactly one backend is enabled,
required only when both (or none) are. Extraction uses the shared transient
`work` area: borgmatic extracts in its container to `/tmp/restore` then copies to
`{{ data_path }}/backups/restore`; borg-ui extracts to `/restore`
(host `{{ data_path }}/backups/restore`). It never touches the borg-ui UI —
no folder creation or Restore click is needed. Passphrase precedence:
`RESTORE_PASSPHRASE` (`make restore PASSPHRASE=...`) -> vault value -> an
interactive hidden prompt if neither is available.

```bash
make restore ARCHIVE=latest ONLY=sonarr,vaultwarden          # single enabled backend -> auto
make restore BACKUP_BACKEND=borgui ARCHIVE=latest          # explicit when both enabled
make restore BACKUP_BACKEND=borgmatic ONLY=netbox PASSPHRASE='…'   # override passphrase
```

## 8. Verified results (docker-1) and gotchas

Non-destructive restore (extract + scratch restore, no live data touched):

- borgmatic archive: `sonarr.db`/`logs.db` integrity `ok`; `vaultwarden`
  29/29 tables + migrations 46/46; `netbox` 198/198 tables; `immich_postgres`
  67/67; `remnawave-db` 37/37; `ntfy` `user.db`/`cache.db` `ok`.
- borg-ui archive: 38 files restored; `sonarr_config.tar.gz` checksum identical
  to source.
- borg-ui DB coverage: borgmatic streams its Postgres dumps via hooks (they are
  never on disk), and borg-ui's container has no `docker`/`pg_dump`, so its plan
  as first configured covered only volume state. To make the two backends cover
  the same data, the host staging script also writes logical dumps of every
  distinct DB server into `backup_dumps_dir` (`{{ data_path }}/backup-dumps`,
  `pg_dumpall` for the shared Postgres + `pg_dump -Fc` for Immich and Remnawave),
  mounted read-only into borg-ui at `/dumps` and added to the plan's
  `source_directories`. borgmatic ignores this directory (its hooks stream their
  own dumps), so there is no duplication. After this, borg-ui's archive covers
  the same volumes, GitLab tarballs and all three Postgres servers as borgmatic
  (41 vs 51 files; borgmatic additionally stores per-DB custom-format dumps and
  its own config/manifest).

Full destructive DR drills (test data), two rounds:

- Round 1 — borgmatic: emptied `sonarr_config` volume + dropped/recreated the
  `vaultwarden` DB; volume restored from the archive (app up) and the DB restored
  (migrations 46/46, 29 tables). borg-ui: emptied `sonarr_config`, restored via
  its API, app up.
- Round 2 — borgmatic: dropped/recreated `netbox` (198 tables before/after,
  `pg_restore` from the archive). borg-ui: emptied `dispatcharr_data`, restored
  `local/dispatcharr_data.tar.gz` via its API, app up with its `db/jwt/logos/...`
  tree intact.

Gotchas:

- **`borgmatic restore --database <name>` reports the dump missing**: borgmatic
  builds the requested dump from `--database <name>` with `hostname=UNSPECIFIED`
  but `port=None`, while the archive dump (and the config entry) carry
  `port=5432`. Its `dumps_match()` is called without a `default_port`, so
  `None != 5432` → no match → "Cannot restore data source dump <name> missing
  from archive". **Fix: pass the configured port**, e.g.
  `borgmatic restore --archive <a> --database seerr --original-port 5432`. The
  project's `make restore ONLY=<db>` avoids the issue entirely (it `pg_restore`s
  the per-DB dump directly). `<host>:<port>` is just borgmatic's on-disk dump
  layout: `borgmatic/postgresql_databases/<hostname>:<port>/<database>`.
- **Traefik does not discover containers added after it started** when it reads
  the Docker API through the read-only `socket_proxy` (the event stream is
  blocked). After deploying any new stack, run `docker restart traefik` (or fix
  the proxy/event path).
- The borg-ui Quick Start "Failed to create parent directory" error happens when
  the backup **location** is placed inside a read-only mount (e.g. under
  `/local`, which is the read-only staging bind). Put the repository under the
  read-write mount (`/borgui/...`) and keep sources under `/local`.
