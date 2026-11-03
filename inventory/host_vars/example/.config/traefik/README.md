# Traefik per-host content

The role renders the edge wiring — entrypoints, the internal `ping`/`metrics`/`api`
entrypoints, the docker provider through `socket_proxy`, the dynamic file
provider, the in-process CrowdSec bouncer plugin and the Cloudflare ACME
resolver — and merges the `*.yml` files of this directory over the static
`traefik.yml` in filename order.

- `*.yml` (this directory) tune the static configuration:
  `log.level`, extra `accessLog` filters, `serversTransport` defaults, ...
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

The role owns `dynamic/middlewares.yml` and `dynamic/tls.yml` (they are
re-rendered on every run); any other `*.yml` there is operator content and is
removed when the matching file disappears from this directory. The role asserts
the edge wiring after the static merge (the :80/:443 entrypoints, the docker
provider endpoint, the dynamic directory and the ACME resolver).
