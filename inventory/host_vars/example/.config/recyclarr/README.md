# Recyclarr per-host content

The role renders only what Recyclarr needs to reach each instance: the
`base_url` and `api_key` under one instance name per enabled arr
(`sonarr.series_hd`, `sonarr.series_4k`, `radarr.movies_hd`,
`radarr.movies_4k`). A disabled instance is absent, so a fragment that targets
it stays inert until it is re-enabled.

Everything that shapes the sync is a `*.yml` fragment here, merged over the
rendered block in filename order (later files win, lists append):

| File | Content |
|---|---|
| `10-quality.yml` | `quality_definition` and the TRaSH guide profile per instance |
| `20-naming.yml` | `media_naming` (folder, file and episode formats) |
| `30-media-management.yml` | `media_management` (Propers/Repacks handling) |

`quality_profiles` entries are guide-backed (`trash_id`), so qualities, custom
formats and their scores come from the TRaSH Guides on every sync instead of
being copied here. The IDs in use are `WEB-1080p` (Sonarr HD), `WEB-2160p`
(Sonarr 4K), `HD Bluray + WEB` (Radarr HD) and `UHD Bluray + WEB` (Radarr 4K);
`recyclarr list quality-profiles sonarr|radarr --raw` prints the full list.

Add custom formats, score overrides or optional CF groups as another fragment:

```yaml
radarr:
  movies_hd:
    custom_formats:
      - trash_ids:
          - b6832f586342ef70d9c128d40c07b872 # Bad Dual Groups
        assign_scores_to:
          - name: HD Bluray + WEB
            score: -10000
```

Watch the result before it is applied:
`docker exec recyclarr recyclarr sync --preview`.
