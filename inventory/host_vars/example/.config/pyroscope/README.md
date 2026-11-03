# Pyroscope per-host content

The role renders the required minimum (HTTP port 4040, the data directory under
the mounted volume, and the retention floor) and merges the `*.yml` files of this
directory over it in filename order.

```yaml
limits:
  compactor_blocks_retention_period: 2160h
```

The role asserts the wiring afterwards (port, storage directory), so a fragment
cannot silently move the data out of the mounted volume.
