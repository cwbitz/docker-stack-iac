# Backup & Restore Runbook

The backup backend is **borg-ui**, a web panel with its own scheduler. The host
produces the artifacts it archives; borg-ui only stores them in its Borg
repository.

## 1. What is backed up

| Kind | Where it is produced | Restored by |
|---|---|---|
| Named volumes (`backup_named_volumes`) | `backup_staging_dir/*.tar.gz` by `stage-backup-volumes.sh` | `make restore` (tar into the volume) |
| Postgres databases (`dump_modes` `hook` entries) | `backup_dumps_dir/<server>-<db>.dump` | `make restore` (`pg_restore`/`psql`) |
| Postgres cluster roles (`postgres-globals.sql`) | `backup_dumps_dir/postgres-globals.sql` by `pg_dumpall --globals-only` | `make restore` creates roles missing on the target; existing roles are untouched |
| GitLab | `gitlab-backup create` + `/etc/gitlab` bind | `make restore` (stages files, runs `gitlab-backup restore`, restarts and checks GitLab) |
| User data binds (media/downloads/nextcloud) | not staged | storage layer, out of scope |

## 2. Schedule and verification

- `backup-staging.timer` runs daily at `backup_schedule_time` (default 02:30,
  `Persistent=true`) and writes the artifacts listed above.
- borg-ui archives them with the plan configured through its API
  (`borgui_backup_cron`, default `0 3 * * *`; empty = no schedule).
- Check the panel: `https://borgui.<domain>` → repository → archives. The plan is
  named after the host and the archive template is `{plan_name}-{now}`.
- Check the host side: `ls -lt /mnt/data/backups/staging /mnt/data/backups/dumps`.

## 3. Restore

```bash
make restore ARCHIVE=latest                       # everything in the latest archive
make restore ARCHIVE=latest ONLY=postgres         # one component
make restore ARCHIVE=latest ONLY=gitlab           # GitLab config + backup restore
make restore ARCHIVE=latest ONLY=mydb             # one database
make restore ARCHIVE=2026-10-27T03:00:00 PASSPHRASE=...
```

`ONLY` accepts a comma-separated list of selectors: any name in
`backup_named_volumes`, any component key or database name from `dump_modes`,
or `gitlab`. Unknown selectors fail before any restore action.

The playbook:

1. asserts the borg-ui container is running (the archive is extracted inside it);
2. resolves `latest` when requested and extracts the archive to
   `{{ data_path }}/backups/restore`;
3. restores every selected named volume, replays `postgres-globals.sql` to create only roles missing on the target cluster (existing roles and passwords are left untouched, so a fresh Postgres volume recovers every role while an existing cluster keeps its current credentials), then restores the selected Postgres dumps;
4. starts every rendered stack again;
5. when GitLab is selected, restores `/etc/gitlab`, stages the GitLab backup
   archive in `gitlab_data`, restarts GitLab to apply config/secrets, stops Puma
   and Sidekiq, runs `gitlab-backup restore` non-interactively with
   `GITLAB_ASSUME_YES=1`, restarts the container, waits for health, and runs
   `gitlab-rake gitlab:check SANITIZE=true`.

If the GitLab container or its `gitlab-backups.tar.gz` artifact is absent, the
GitLab step skips safely; a backups archive without `gitlab-etc.tar.gz` fails
instead of restoring without secrets/config.

The passphrase comes from `RESTORE_PASSPHRASE` or `vault_borgui_repo_passphrase`;
without either it prompts once (hidden input).

## 4. Failure modes

| Symptom | Cause | Action |
|---|---|---|
| `borg-ui is not running` | scheme disabled or container down | enable `apps.backup.borgui.enable`, deploy, retry |
| `Unknown ONLY selector(s)` | selector is not a volume, `dump_modes` component/database, or `gitlab` | use one of the selectors listed in the failure message |
| `skip <db> (no dump)` | the staging run did not produce that dump | check `backup_dumps_dir`, rerun the staging timer, re-run the plan |
| `Restore postgres globals: all roles already exist; skipped` | target cluster already has every role from the archive | no action; existing roles/passwords are preserved |
| `skip <volume> (no archive)` | the volume is not in `backup_named_volumes` or was excluded | check the volume list + `dump_modes` |
| `gitlab-backups.tar.gz` missing | the archive was produced before GitLab existed or staging failed | verify staging artifacts, then rerun the backup plan |
| GitLab restore failed | version mismatch, missing secrets, or `gitlab-backup restore` error | inspect the task output; restored `/etc/gitlab` and the backups volume remain staged for the manual recovery command printed by the task |
| archive list empty | plan never ran / no archives in the repo | check the borg-ui plan schedule and UI history |
