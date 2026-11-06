# Infisical per-host content

The role renders the startup minimum for Infisical's dedicated Redis
(`requirepass` from the vault, `appendonly yes`, `maxmemory-policy noeviction`)
and appends the `*.conf` files of this directory in filename order. Later
definitions win, so a fragment tunes the instance without touching the role:

```conf
# Keep the queue writable under pressure; raise the cap only above the
# instance's observed working set.
maxmemory 256mb
maxmemory-policy noeviction
```

`appendonly yes` and `maxmemory-policy noeviction` are Infisical's requirement
(the job queue is persistent), so keep them in any fragment that restates the
policy. The file this produces is `/home/<data_user>/stacks/infisical/redis.conf`
(mode 0600), mounted read-only into the `infisical_redis` container.
