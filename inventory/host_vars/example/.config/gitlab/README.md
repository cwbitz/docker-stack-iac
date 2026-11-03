# GitLab per-host content

The role renders the required minimum into `gitlab.rb` — `external_url`, the
time zone, backup retention, the disabled bundled Prometheus/registry, the
Traefik-facing nginx listeners, telemetry off, plus the Authentik OIDC block
while that integration is enabled — and appends every `*.rb` file of this
directory after it, in filename order (omnibus is Ruby: a later assignment wins).

```ruby
puma['worker_processes'] = 2
sidekiq['max_concurrency'] = 10
```

Anything omnibus accepts works here (`gitlab_rails[...]`, `nginx[...]`,
`postgresql[...]`, ...). Keep `external_url`, the nginx listeners and
`letsencrypt['enable'] = false` out of the fragments: they carry the wiring the
edge depends on, and the role restarts GitLab when the merged file changes.
