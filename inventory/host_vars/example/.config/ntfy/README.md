# ntfy per-host content

The role renders the required minimum (public `base-url`, the `:80` listener,
`template-dir`, the cache/attachment directories, the auth
database with its admin user and `require-login`, plus the iOS upstream relay
while its token is configured) and merges the `*.yml` files of this directory
over it in filename order. `limits.yml` is the reference for the cache and
attachment/visitor limits; a host needs no file here until it wants to change
something.

```yaml
# raise the per-message attachment ceiling
attachment-file-size-limit: "25M"
```

Keep `base-url`, `listen-http`, `auth-file` and `require-login` out of the
fragments: the role asserts them after the merge, because the Grafana alert
receiver and the Traefik router depend on them.

`templates/grafana.yml` is the Grafana webhook template (the Go template that
formats a Grafana alert into the ntfy title and message). The contact point
references `?template=grafana`, so a host that enables the ntfy receiver must
provide it; the role copies it into the mounted `templates/` directory and
restarts ntfy when its checksum changes. Without the file the role renders a
minimal valid fallback (the common summary as title and message), so publishing
does not fail; the full format lives in this file.
