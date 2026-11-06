# n8n per-host content

The role renders the wiring into `.env` — the public URL, encryption key, the
shared Postgres/Valkey connection, the task-runner and Assistant module flags,
and the sandbox/LLM keys — and appends the `*.env` files of this directory after
it in filename order (later keys win). `policy.env` is the reference for the
telemetry policy; set it here rather than in the role.

`N8N_TASK_RUNNERS_ENABLED` and `N8N_ENABLED_MODULES` stay in the role: they wire
the sandbox sidecars and are not operator content.

A `.env` change recreates the container (Docker Compose does not re-read
`env_file` on a restart), so the new value reaches the process.
