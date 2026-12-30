# backup

`roles/backup/` (`backup` tag, `roles/backup/tasks/main.yml`): host-level scheduled
backups. `main.yml` registers the **borg-ui** scheme and dispatches it to
`borgui.yml` (`borgui_tasks.yml` + `borgui_api.yml`), so another scheme can be
added later by registering one line plus its task file.

**Artifact production is backend-agnostic and lives on the host.** The
`backup-staging.timer` unit runs `/usr/local/bin/stage-backup-volumes.sh` daily at
`backup_schedule_time` (default 02:30, `Persistent=true`). The script follows the
canonical `dump_modes` map (`roles/helpers/vars/dump_modes.yml`, loaded via
`helpers tasks_from=dump_modes`):

- `hook` entries with a `conn` are dumped logically into `backup_dumps_dir`
  (`{{ data_path }}/backups/dumps`, `<server>-<db>.dump`), including the
  in-stack Immich PostgreSQL (`immich_postgres`/`immich`);
- `api` entries get a consistent SQLite `.backup` via
  `/usr/local/bin/backup-sqlite-volume.sh` (Online Backup API, safe on a live file);
- `quiesce` entries stop their container for the copy (a `trap` guarantees restart);
- `native` runs the app's own backup;
- `cache: snapshot|quiesce|none` covers Redis/Valkey-class state;
- the remaining `backup_named_volumes` are tarred into `backup_staging_dir`
  (`{{ data_path }}/backups/staging`), with GitLab's special case
  (`gitlab-backup create` + `/var/opt/gitlab/backups` and the `/etc/gitlab` host bind
  incl. `gitlab-secrets.json`).

Bind-mounted user data (media/downloads/nextcloud) and rendered compose stacks are
deliberately **not** backed up.

**borg-ui** (`tasks/borgui_tasks.yml`, `templates/borgui/`, gated on
`apps.backup.borgui.enable`) is a web panel with its own scheduler and
repositories, mounted at `borgui.<domain>` via `chain-private` (built-in login;
OIDC is UI-configured and gated by `apps.backup.borgui.oidc_enable`). It
mounts the staging artifacts read-only (`/staging`, `/dumps`), its repositories rw
(`/borgui/<host>` on the host at `{{ data_path }}/backups/borgui/<host>`) and a
transient restore area (`/restore`). Its stack ships a dedicated privileged docker
socket proxy (EXEC/POST/START/STOP, internal `backend_net`) separate from the
read-only `socket_proxy`, uses an in-process cache and keeps its SQLite app DB in
the `borgui_data` volume. Repository + plan setup is repeatable through the
borg-ui REST API (`tasks/borgui_api.yml`); the plan sources are fixed
(`/staging` + `/dumps`, `roles/backup/vars/main.yml`), while the repository/plan
knobs live in the role defaults and `borgui_backup_cron` /
`borgui_api_run_after_configure` are operator knobs. When
`borgui_api_run_after_configure` is true, every deploy intentionally runs the
staging service and triggers the plan, so that run produces a fresh archive and
reports changed; the verify-only contract is `changed=0` with the knob false.
The repository passphrase is generated as `vault_borgui_repo_passphrase`.

borg-ui serves no `/metrics`, so backup freshness is published from its own
database. The heartbeat is **operator content**: `borgui-heartbeat.sh`,
`.service` and `.timer` under `.config/borgui/` (the committed reference files
carry the schedule, the repository/database/textfile paths and the query). The
role copies them when all three are present, enables the timer and removes the
units, script and metric file when they are absent; an incomplete set fails the
deploy. The script writes `borgui_last_backup_completed_seconds` into the
node_exporter textfile directory, and the Grafana rule *Borg UI backup stale*
alerts when the newest completed run is older than 36h.

A modular `playbooks/restore.yml` / `make restore` restores named volumes,
missing Postgres cluster roles from `postgres-globals.sql` (existing roles are
left untouched), per-database Postgres dumps and GitLab files from an archive (`ARCHIVE=latest`,
`ONLY=<component|db|volume>`); it extracts inside the borg-ui container, so
borg-ui must be running, and the passphrase comes from `RESTORE_PASSPHRASE`
(`make restore PASSPHRASE=...`) or the vault. Wired into `playbooks/site.yml` as
**Phase 8**.
