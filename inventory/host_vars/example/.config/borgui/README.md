# borg-ui per-host content

The backup heartbeat is operator-owned:

- `borgui-heartbeat.sh` — writes the last completed borg-ui run into the
  node_exporter textfile directory. Fill in the repository, the borg-ui SQLite
  database path and the textfile path for this host.
- `borgui-heartbeat.service` / `.timer` — run it on the schedule in the timer.

The role copies the three files when present and enables the timer; removing
them (or the timer) disables the heartbeat. The repository targets and backup
plans themselves stay in the borg-ui UI.
