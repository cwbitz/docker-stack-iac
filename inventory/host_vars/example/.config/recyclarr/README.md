# Recyclarr per-host content

The role renders the required minimum — one `sonarr`/`radarr` (and 4K) section
per enabled arr instance, wired with its API key and root folder — and merges
the `*.yml` files of this directory over it in filename order.

Extra quality profiles, custom formats and per-instance overrides belong here:

```yaml
radarr:
  movies:
    quality_definition:
      type: movie
```

The `sonarr`/`radarr`/`sonarr-4k`/`radarr-4k` keys the role rendered are only
present while that instance is enabled, so a fragment for a disabled instance is
inert until it is turned on.
