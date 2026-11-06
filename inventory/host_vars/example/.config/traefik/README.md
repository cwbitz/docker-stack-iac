# Traefik per-host content

The role renders the edge wiring — the `web`/`websecure` entrypoints, the
docker provider through `socket_proxy`, the dynamic file provider and the
in-process CrowdSec bouncer plugin while `crowdsec_plugin_enabled` is on — and
merges the `*.yml` files of this directory over that static `traefik.yml` in
filename order. TLS/ACME resolvers, log/access-log policy, metrics, the API and
tracing are operator content and belong in these fragments (the role asserts
the Cloudflare ACME resolver exists after the merge).

- `*.yml` (this directory) tune the static configuration:
  `certificatesResolvers`, `entryPoints`, `log.level`, extra `accessLog`
  filters, `serversTransport` defaults, ...
- `dynamic/*.yml` are copied into the file provider's directory
  (`/etc/traefik/dynamic`) and loaded as Traefik dynamic configuration. This is
  where non-Docker core-infra routers belong:

```yaml
http:
  routers:
    nas:
      entryPoints: [websecure]
      rule: "Host(`nas.example.com`)"
      middlewares: ["chain-private@file"]
      tls:
        certResolver: "cloudflare"
      service: "nas-backend"
  services:
    nas-backend:
      loadBalancer:
        serversTransport: "selfsigned"
        servers:
          - url: "https://192.0.2.20:5001"
```

- `middlewares/*.yml` are merged over the role's dynamic middlewares in
  filename order: add an allowlist range, change the rate limit, tune the
  security headers or extend a chain. A list you declare replaces the base
  list (`list_merge: replace`), so a fragment can narrow an allowlist.
- `tls/*.yml` are merged over the role's TLS options (minimum version, cipher
  suites, curve preferences, extra options).

The rendered `dynamic/middlewares.yml` and `dynamic/tls.yml` stay role-owned;
any other `*.yml` in `dynamic/` is operator content and is removed when the
matching file disappears from this directory. The role asserts the edge wiring
after each merge: the :80/:443 entrypoints, the docker provider endpoint, the
dynamic directory, the ACME resolver, the private/public chains, the
CrowdSec-gated `auth-crowdsec` middleware and the TLS default option.
