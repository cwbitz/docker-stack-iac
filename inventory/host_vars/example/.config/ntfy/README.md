# ntfy per-host content

The role renders the required minimum (public `base-url`, the `:80` listener,
`template-dir`, the cache/attachment directories and their limits, the auth
database with its admin user and `require-login`, plus the iOS upstream relay
while its token is configured) and merges the `*.yml` files of this directory
over it in filename order. A host needs no file here until it wants to change
something.

```yaml
# raise the per-message attachment ceiling
attachment-file-size-limit: "25M"
```

Keep `base-url`, `listen-http`, `auth-file` and `require-login` out of the
fragments: the role asserts them after the merge, because the Grafana alert
receiver and the Traefik router depend on them.
