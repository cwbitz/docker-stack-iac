# GitLab per-host content

The role renders the wiring into `gitlab.rb` — `external_url`, the time zone,
the generated `initial_root_password`, Let's Encrypt off, the Traefik-facing
nginx listeners and the Authentik OIDC block while that integration is enabled
— and appends every `*.rb` file of this directory after it, in filename order
(omnibus is Ruby: a later assignment wins).

`footprint.rb` is the reference for the host budget and overhead policy: Puma
workers, Sidekiq concurrency, the disabled bundled Prometheus/registry and
native backup retention; usage ping is rendered by the role from
`apps.dev.gitlab.telemetry_enabled`. Anything omnibus accepts works here
(`gitlab_rails[...]`, `nginx[...]`, `postgresql[...]`, ...).

Keep `external_url`, the nginx listeners and `letsencrypt['enable'] = false` out
of the fragments: they carry the wiring the edge depends on, and the role
restarts GitLab when the merged file changes.
