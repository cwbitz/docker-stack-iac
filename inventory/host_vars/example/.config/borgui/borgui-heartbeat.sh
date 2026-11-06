#!/bin/sh
# Publish the last completed borg-ui backup run as a node_exporter textfile.
# Replace the repository, borg-ui database and textfile paths with this host's.
set -eu

REPO="/home/<data-user>/backups/borgui"
DB="/var/lib/docker/volumes/borgui_data/_data/borg.db"
OUT="/var/lib/prometheus/node-exporter/borgui.prom"

latest="$(python3 - "$DB" <<'PY'
import datetime
import sqlite3
import sys

try:
    con = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True, timeout=5)
    row = con.execute(
        "select max(completed_at) from backup_plan_runs where status = 'completed'"
    ).fetchone()
    value = row[0] if row else None
    if value:
        stamp = datetime.datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S")
        print(int(stamp.replace(tzinfo=datetime.timezone.utc).timestamp()))
except Exception:
    pass
PY
)"

if [ -z "$latest" ]; then
  latest="$(find "$REPO" -type f -printf '%T@\n' 2>/dev/null | sort -n | tail -1 | cut -d. -f1)"
fi
[ -n "$latest" ] || exit 0

tmp="${OUT}.tmp"
{
  echo "# HELP borgui_last_backup_completed_seconds Unix time of the last completed Borg UI backup run"
  echo "# TYPE borgui_last_backup_completed_seconds gauge"
  echo "borgui_last_backup_completed_seconds ${latest}"
} > "$tmp"
mv "$tmp" "$OUT"
