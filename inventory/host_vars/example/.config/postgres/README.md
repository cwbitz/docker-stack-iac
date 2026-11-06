# Postgres per-host content

The role renders `listen_addresses = '*'` (the backend network needs it) and
appends the `*.conf` files of this directory in filename order. Later settings
win, so a fragment overrides the base. `tuning.conf` is the reference for
the connection and memory limits; a host needs no file here while the image
defaults are fine.

The file this produces is `/home/<data_user>/stacks/postgres/postgresql.conf`,
mounted read-only and selected with `-c config_file=...`. A checksum change
restarts the container, then waits for `pg_isready` before the role touches the
databases.
