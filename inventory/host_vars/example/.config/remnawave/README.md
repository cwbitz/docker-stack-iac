# Remnawave per-host content

The role renders the operational environment into `.env` (database, socket,
secrets, panel and subscription domains, metrics, short-UUID settings) and
appends the `*.env` files of this directory after it in filename order — a key
set here wins. Only put what differs from the role; everything the role derives
(secrets, domains, ports) would otherwise drift.

A `.env` change recreates the panel (Docker Compose does not re-read `env_file`
on a restart), so the value reaches the process.

## Config profile

The Xray config profile is rendered by the role from
`roles/infra/templates/remnawave/config-profile-reality-hy2.json.j2`. It embeds
the generated REALITY private key and short IDs, so it is not an operator file
in this directory; change its fields through the `apps.infra.remnawave.*` knobs.

## Declarative proxy topology

Remnawave keeps the proxy topology in its database; two files describe it:

| File | Content |
|---|---|
| `nodes.yml` | `profile:` — the Xray config profile, keyed by **inbound tag** (`profile.inbounds.vless-reality`, `profile.inbounds.hysteria2`: listen port, camouflage SNI, shortId count, minimum REALITY client version, HY2 domain/port/obfuscation) — then `nodes:`, one entry per proxy server, each with an `inbounds:` map of the same tag → its client-facing endpoint (a host) |
| `subscribers.yml` | the subscription users (end users), upserted by `username` with traffic limit, reset strategy, expiry, squads, tags, description, Telegram id and per-user HWID limit |
| `squads.yml` | optional internal squads (name + inbound tags) and external squads (subscription appearance). Absent = no squad is created and the panel's `Default-Squad` is left untouched |

A host is **one protocol endpoint (inbound) on one node**, not a machine: a node
running REALITY + Hysteria2 declares two entries, so N physical nodes with both
protocols is 2N endpoints. `remark` is the panel's host identifier and the name
clients see after parsing the subscription; it defaults to `<node>-<inbound>`.
Renaming is safe: a host whose remark changed is matched again by its
`(node, inbound)` pair and patched in place, and a node whose name changed is
matched by its address — no record is duplicated.

`nodes[].name` is the panel's **internal** node identifier (users never see it);
what end users see is the host `remark`. There is no separate `hosts.yml`: an
endpoint carries node-specific attributes (public IP, HY2 domain), so it cannot
be shared across nodes.

All files are upserts: existing records are patched when they drift and never
deleted. `profile` also carries the knobs that used to live in `apps.yml`; that
file now only exposes `enabled` and `admin_username`.

A subscriber may only reference a squad that exists: the deploy fails with the
unknown name instead of silently emptying the user. A subscriber with no
`internal_squads` gets no squad (and therefore an empty subscription) — declare
the squads in `squads.yml` first.

## Node key

The node `SECRET_KEY` is **panel-wide**, not per node: `GET /api/keygen` returns
a signed token built from the panel's keygen material, and every node uses it.
When at least one declared node is not connected (or the key is not stored yet),
the deploy fetches a fresh token and writes it to this host's vault as
`vault_remnawave_node_secret_key`.

Copy that value into each node's own project vault as
`vault_remnanode_secret_key` (`make print HOST=<hostname>` prints the stored
value); this project never writes into another repository. Once all nodes are
connected the refresh is skipped, so a steady-state deploy does not rewrite the
vault. After the panel database is rebuilt the keygen material changes, the
nodes show as disconnected, and the next deploy re-issues the token — copy it to
the nodes again.

## Best-practice knobs worth setting here

```env
# Keep the panel's webhooks and metrics private; only the subscription endpoint
# is public.
WEBHOOK_ENABLED=false

# Longer short-UUIDs make link guessing harder; the panel default is 16 (nanoid).
SHORT_UUID_METHOD=nanoid
SHORT_UUID_LENGTH=24
```

`SUB_PUBLIC_DOMAIN`, `PANEL_DOMAIN` and `FRONT_END_DOMAIN` are derived from the
role's subdomain knobs and must not be overridden here — a mismatch between the
link host and the served certificate breaks every client.

## What is still not file configuration

Internal squads (beyond the managed one), users, per-user traffic limits,
templates and integration settings are application state: create them in the UI
or through the API. The role already creates the config profile, the first
squad and the `admin` user.
