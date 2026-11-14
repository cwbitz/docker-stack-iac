# FlareSolverr and flaresolverr-dispatcharr-bridge

The stack runs one FlareSolverr container, shared by Prowlarr and the bridge.
Prowlarr points at `http://flaresolverr:8191`; `flaresolverr-dispatcharr-bridge`
uses the same endpoint.

`flaresolverr-dispatcharr-bridge` is still required: Dispatcharr has no native
FlareSolverr client, and nginx cannot call FlareSolverr's JSON API. The bridge
solves a host once, caches the cookies and User-Agent, and returns them as
`X-Cf-Cookie` / `X-Cf-User-Agent` for the upstream request.

One shared container is the chosen trade-off: lower footprint, with visible
queueing when both consumers burst at the same time; a 4+4 split scales better
under eight concurrent solves but doubles the browser footprint.

## Settings

`settings.yml` is operator-owned:

```yaml
log_level: "info"
port: 8191
timeout_ms: 60000
cache_ttl: 1800
flaresolverr_bridge_port: 8090
solver_url: "http://flaresolverr:8191/v1"
default_user_agent: "Mozilla/5.0 ..."
```

The FlareSolverr container reads `log_level`, `port` and `timeout_ms`;
`flaresolverr-dispatcharr-bridge` reads `solver_url` (default
`http://flaresolverr:8191/v1`), `timeout_ms`, `cache_ttl`,
`default_user_agent` and `flaresolverr_bridge_port`.

## Consumers

Only a consumer that actually fetches a page through FlareSolverr belongs in
`clients/`:

```yaml
# clients/dispatcharr.yml
hosts:
  example.com: {}
```

- `dispatcharr.yml` is the flaresolverr-dispatcharr-bridge allowlist: the host names match
  `referers.yml` entries with `cf: true`.
- Do not add `sonarr.yml`: Sonarr does not call FlareSolverr. Prowlarr/Jackett
  own indexer Cloudflare and point at FlareSolverr with their own settings.
- A host not listed here gets `204` from flaresolverr-dispatcharr-bridge; nginx keeps its normal
  headers.

## nginx-iptv integration

A mapping with `cf: true`:

```yaml
- id: "example-cf"
  scheme: "https"
  host: "stream.example.com"
  path: "/live/"
  solve_path: "/live/playlist.m3u8"
  cf: true
```

`nginx-iptv` calls `flaresolverr-dispatcharr-bridge` through an internal `auth_request`; the
resolver solves `solve_path` (the manifest, not just the host root) and the
mapping passes the returned cookies and User-Agent upstream.

Limits:

- Header injection only. A host that binds `cf_clearance` to the browser TLS/JS
  fingerprint can still reject nginx; that needs a full browser-fetch proxy,
  not just cookies.
- Bunny Shield, geo restrictions and token expiry are not solved by
  FlareSolverr.
