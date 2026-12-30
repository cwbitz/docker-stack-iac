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

`settings.yml` is the desired state of GitLab Admin Area -> Settings
(application settings), keyed by the GitLab application-setting names. The
deploy reconciles it through the GitLab Rails application-settings update service
and reports only keys that differ. Secret settings stay in `vault.yml` and are
not accepted in this file. The three runner token expiration intervals
(`runner_token_expiration_interval`, `group_runner_token_expiration_interval`,
`project_runner_token_expiration_interval`) also govern runner-token automation:
when all three are empty and `apps.dev.gitlab.runner_enable` is true, the deploy
creates or reuses the instance runner and writes its authentication token into
`vault_gitlab_runner_token`; when any interval is set, the deploy leaves the
token operator-maintained.
