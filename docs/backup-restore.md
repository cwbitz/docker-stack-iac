# Backup & Restore Runbook

The backup backend is **borg-ui**, a web panel with its own scheduler. The host
produces the artifacts it archives; borg-ui only stores them in its Borg
repository.

## 1. What is backed up

| Kind | Where it is produced | Restored by |
|---|---|---|
| Named volumes (`backup_named_volumes`) | `backup_staging_dir/*.tar.gz` by `stage-backup-volumes.sh` | `make restore` (tar into the volume) |
| Postgres databases (`dump_modes` `hook` entries) | `backup_dumps_dir/<server>-<db>.dump` | `make restore` (`pg_restore`/`psql`) |
| GitLab | `gitlab-backup create` + `/etc/gitlab` bind | `make restore` stages the files, then `gitlab-backup restore` |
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
make restore ARCHIVE=latest ONLY=mydb             # one database
make restore ARCHIVE=2026-10-27T03:00:00 PASSPHRASE=...
```

The playbook:

1. asserts the borg-ui container is running (the archive is extracted inside it);
2. resolves `latest` when requested and extracts the archive to
   `{{ data_path }}/backups/restore`;
3. restores every selected named volume, then the selected Postgres dumps, then
   stages GitLab's files (`gitlab-backup restore` is a manual follow-up);
4. starts every rendered stack again.

The passphrase comes from `RESTORE_PASSPHRASE` or `vault_borgui_repo_passphrase`;
without either it prompts once (hidden input).

## 4. Failure modes

| Symptom | Cause | Action |
|---|---|---|
| `borg-ui is not running` | scheme disabled or container down | enable `containers.backup.borgui.enabled`, deploy, retry |
| `skip <db> (no dump)` | the staging run did not produce that dump | check `backup_dumps_dir`, rerun the staging timer, re-run the plan |
| `skip <volume> (no archive)` | the volume is not in `backup_named_volumes` or was excluded | check the volume list + `dump_modes` |
| archive list empty | plan never ran / no archives in the repo | check the borg-ui plan schedule and UI history |
