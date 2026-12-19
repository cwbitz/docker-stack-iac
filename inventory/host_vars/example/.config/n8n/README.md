# n8n per-host content

The role renders the wiring into `.env` — the public URL, encryption key,
telemetry and update-check switches (`apps.productivity.n8n.telemetry_enabled`
and `update_check_enabled`), the shared Postgres/Valkey connection, the
task-runner and Assistant module flags, and the sandbox/LLM keys — and appends
the `*.env` files of this directory after it in filename order (later keys
win).

`N8N_DIAGNOSTICS_ENABLED` and `N8N_VERSION_NOTIFICATIONS_ENABLED` come from
`apps.yml`; other environment overrides may live here.

`N8N_TASK_RUNNERS_ENABLED` and `N8N_ENABLED_MODULES` stay in the role: they wire
the sandbox sidecars and are not operator content.

A `.env` change recreates the container (Docker Compose does not re-read
`env_file` on a restart), so the new value reaches the process.
