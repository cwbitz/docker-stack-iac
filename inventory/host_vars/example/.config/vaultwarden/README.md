# Vaultwarden per-host content

The role renders the wiring into `.env` — `DOMAIN`, the derived `ADMIN_TOKEN`
hash, `DATABASE_URL` and `TZ` — and appends the `*.env` files of this directory
after it in filename order (later keys win). `policy.env` is the reference
for the registration and websocket policy; change it here rather than in the
role.

A `.env` change recreates the container (Docker Compose does not re-read
`env_file` on a restart), so the new value reaches the process.
