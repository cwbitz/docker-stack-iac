# Valkey per-host content

The role renders the generated `requirepass` (the credential every backend
client uses) and appends the `*.conf` files of this directory in filename
order. Later settings win. Add a fragment only for a policy the stack needs,
such as a `maxmemory`/`maxmemory-policy` pair; the image defaults are used
otherwise.

The file this produces is `/home/<data_user>/stacks/valkey/valkey.conf`
(mode 0600), mounted read-only. A checksum change restarts the container and
waits for `PING`.
