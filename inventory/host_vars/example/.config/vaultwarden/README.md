# Vaultwarden per-host content

The role renders only the wiring into `.env` — `DOMAIN`, the derived `ADMIN_TOKEN`
hash, `DATABASE_URL`, `TZ`, `IP_HEADER_TRUSTED_PROXIES` and, while
`apps.productivity.vaultwarden.oidc_enabled` is true, the `SSO_ENABLED` /
`SSO_AUTHORITY` / `SSO_CLIENT_ID` / `SSO_CLIENT_SECRET` pair. Every other
setting is operator content: the `*.env` files of this directory are appended
after the rendered block in filename order, so a key set here wins.

`policy.env` carries the registration, vault-feature, session, proxy and SSO
policy. `WEB_VAULT_ENABLED="false"` disables the browser Web Vault entirely
(only the mobile/desktop/extension clients and their sync API stay reachable);
keep it `"true"` when the vault is used from a browser. SMTP (invitations,
verification, email 2FA) belongs in `smtp.env`.

These settings are environment-only: leave the matching fields empty in the
admin panel, because a value stored in the admin panel overrides the
environment for most of them.

A `.env` change recreates the container (Docker Compose does not re-read
`env_file` on a restart), so the new value reaches the process.

## User accounts

The server never sees a master password: the vault key is derived client-side
from it, so no playbook and no admin-API call can create a *usable* account.
Two supported paths:

- SSO (default here): with `SSO_SIGNUPS_ALLOWED="true"` the first login through
  Authentik provisions the account, and `SSO_SIGNUPS_MATCH_EMAIL="true"` links it
  to an account that already exists with the same address.
- Local accounts: enable `SIGNUPS_ALLOWED` for self-registration, or keep
  `INVITATIONS_ALLOWED` and configure SMTP so an invite email lets the invitee
  set their own master password.
