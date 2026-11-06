# Remnawave per-host content

The certificate renewal script and its systemd units are operator-owned:

- `remnawave-cert.sh` — issue/renew the HY2 certificate (Cloudflare DNS-01).
  Copy it to a host path of your choice (the role installs it at
  `/usr/local/bin/remnawave-cert.sh`) and fill in the certbot directory, the
  published PEM directory, the HY2 hostname, the ACME e-mail and the pinned
  certbot image tag.
- `remnawave-cert-renew.service` / `.timer` — the daily renewal trigger.

`cloudflare.ini` (the Cloudflare token) and the Config Profile payload (the
REALITY private key and the HY2 obfs password) stay role-rendered: they carry
credentials from the vault and are never operator files.
