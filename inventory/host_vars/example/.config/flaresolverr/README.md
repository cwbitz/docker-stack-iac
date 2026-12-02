# FlareSolverr

The stack runs one FlareSolverr container for Prowlarr, which points at
`http://flaresolverr:8191`. Dispatcharr does not use it: the referer proxy
forwards the operator headers, but it does not solve Cloudflare challenges.

## Settings

`settings.yml` is operator-owned:

```yaml
log_level: "info"
port: 8191
timeout_ms: 60000
```

The FlareSolverr container reads all three values.
