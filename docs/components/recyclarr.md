# Recyclarr

Recyclarr keeps the Servarr instances' quality profiles, custom formats, quality
sizes and naming in line with the TRaSH Guides. It runs as a persistent server:
the container starts `recyclarr-server`, syncs on the built-in schedule rendered
into `settings.yml` (`server.schedule.cron`, daily at midnight) and serves its
HTTP API on `:7982` (health probes and metrics on `:7983`). Sync state lives
under `/config`. The server refuses to start without `RECYCLARR_API_KEY`; the
deploy generates it into the vault.

## Workflow

1. **Read the config** — `/config/recyclarr.yml`, assembled at deploy time from
   the role's startup minimum (`base_url` + `api_key` per enabled instance)
   merged with the `*.yml` fragments of `inventory/host_vars/<host>/.config/recyclarr/`
   in filename order.
2. **Fetch the guide resources** — the selected TRaSH quality profile, its
   custom formats and scores come from the official trash-guides provider and
   are cached under `/config/resources`.
3. **Synchronize** — create or update the quality profiles, quality definitions,
   custom formats, naming and media-management settings through each instance's
   `X-Api-Key` API. Only what the config names is touched; guide-backed profiles
   are tracked by `trash_id`, so they survive renames.
4. **Record state** — the sync state under `/config/state` is what lets a
   profile be renamed or a custom format be deleted instead of duplicated.

The scheduled run is the normal path; a manual run is
`docker exec recyclarr recyclarr sync`, and `--preview` prints the planned
changes without applying them.

## File layout

| Path | Owner | Content |
|---|---|---|
| `roles/hms/templates/recyclarr/recyclarr.yml.j2` | role | startup minimum only: one instance per enabled arr with `base_url` and `api_key` |
| `roles/hms/templates/recyclarr/settings.yml.j2` | role | server schedule (`server.schedule.cron`, daily at midnight) |
| `inventory/host_vars/<host>/.config/recyclarr/*.yml` | operator | every sync setting, merged over the startup minimum |
| `inventory/host_vars/<host>/.config/recyclarr/settings/*.yml` | operator | server settings (schedule, log janitor, notifications), merged over the role's `settings.yml` |
| `/config/recyclarr.yml` | rendered | the merged result; overwritten on each deploy |
| `/config/settings.yml` | rendered | server settings; overwritten on each deploy |
| `/config/{state,resources,logs}` | container | sync state, guide cache, logs — regenerated, never backed up |

Instance names are fixed by the role: `sonarr.series_hd`, `sonarr.series_4k`,
`radarr.movies_hd`, `radarr.movies_4k`. `base_url` is the instance identity, so
changing the host or port makes Recyclarr treat it as a new instance (the old
sync state no longer applies).

## TRaSH guide profiles in use

| Instance | TRaSH profile | `trash_id` |
|---|---|---|
| `sonarr.series_hd` | WEB-1080p | `72dae194fc92bf828f32cde7744e51a1` |
| `sonarr.series_4k` | WEB-2160p | `d1498e7d189fbe6c7110ceaabb7473e6` |
| `radarr.movies_hd` | HD Bluray + WEB | `d1d67249d3890e49bc12e275d989a7e9` |
| `radarr.movies_4k` | UHD Bluray + WEB | `64fb5f9858489bdac2af690e27c8f42f` |

`recyclarr list quality-profiles sonarr --raw` (and `radarr`) prints every ID
with its guide URL. Guide-backed profiles also pull their custom formats,
scores and quality sizes, which is why the fragments stay small: only the
settings the guide does not own are written out.

## Instance configuration reference

### Basic setup

| Key | Meaning | Best practice |
|---|---|---|
| `<service_type>` | `sonarr` or `radarr`; the top-level key | one per service type, never a made-up type |
| `<instance_name>` | Identifier for one instance, unique across the file | short, stable, derived from the role's layout; renaming loses the tracked state |
| `base_url` | URL Recyclarr calls, `http`/`https` | the in-network service URL (`http://sonarr:8989`), not the Traefik hostname: no TLS hop and no proxy rate limit |
| `api_key` | Instance API key | injected from the vault; never written by hand into the file |

### Quality definition

| Key | Meaning | Best practice |
|---|---|---|
| `quality_definition.type` | Which TRaSH size table applies (`series`, `movie`, ...) | set it — without it the guide's size recommendations are not applied |
| `quality_definition.preferred_ratio` | Where the "preferred" size sits between min and max (`0.0`–`1.0`) | leave unset to use the guide values; `0.5` centers it |
| `quality_definition.qualities[].name` | Quality to override | only override the qualities you actually need to differ |
| `quality_definition.qualities[].min` / `.max` / `.preferred` | MB per minute of runtime | keep min ≤ preferred ≤ max; `unlimited` is accepted for max/preferred |

On Sonarr v5 the sizes live per profile instead of per instance; the
profile-level `quality_definition` is then the one that applies.

### Quality profiles

| Key | Meaning | Best practice |
|---|---|---|
| `quality_profiles[].trash_id` | Guide profile to sync wholesale (qualities, scores, CFs, sizes) | the default choice — preferred over copying the guide into YAML |
| `quality_profiles[].name` | Profile name; with `trash_id` it may override the guide name | omit it unless the local name must differ; Recyclarr follows the `trash_id`, so renaming later is safe |
| `reset_unmatched_scores.enabled` | Zero every CF score the config does not manage | `true` on guide-backed profiles: it stops stale scores from accumulating |
| `reset_unmatched_scores.except` / `.except_patterns` | CF names / regex excluded from that reset | use it for CFs you score by hand |
| `score_set` | Named TRaSH score preset (1080p vs 2160p vs anime) | only with a manual profile; guide profiles carry their own |
| `min_format_score` | "Minimum Custom Format Score" for new downloads | start at the guide value; raise it to demand better releases |
| `min_upgrade_format_score` | Same threshold for upgrades of existing files | keep at or below `min_format_score` |
| `upgrade.allowed` | Whether the profile upgrades existing files | `true` for library quality growth |
| `upgrade.until_quality` | Quality at which upgrading stops | must exist in the profile's qualities; pair it with `until_score` |
| `upgrade.until_score` | CF score at which upgrading stops | set both so a perfect release does not keep re-downloading |
| `qualities[]` | Full quality list/group order for the profile | only for a manual profile, or to narrow a guide profile — it **replaces** the list, so include everything you want |
| `qualities[].enabled` | Allow/disallow a quality | `false` rather than deleting an entry: removing shifts the order and changes cutoff behaviour |
| `quality_sort` | Where specified qualities sort (`top`/`bottom`) | `top` (default) keeps manual search order intuitive; `bottom` only when deliberately placing new qualities under unlisted ones |
| `quality_definition` (per profile) | Profile-level sizes (Sonarr v5) | set it only when one instance needs different sizes per profile |

### Custom formats

| Key | Meaning | Best practice |
|---|---|---|
| `delete_old_custom_formats` | Delete CFs that the config or guide no longer lists (only ones Recyclarr created) | `true`: keeps the instance from filling with retired CFs |
| `custom_formats[].trash_ids` | CFs to sync | use `recyclarr list custom-formats <service> --raw` for IDs and leave a `# name` comment |
| `custom_formats[].score` | Entry-level default score for every profile under `assign_scores_to` | use it to apply one policy across several profiles |
| `assign_scores_to[].name` / `.trash_id` | Profile(s) receiving the scores | `trash_id` for guide-backed profiles (names may change), `name` for manual ones and variants |
| `assign_scores_to[].score` | Per-profile score override | the place for local policy; it beats the entry score and the guide |

### Custom format groups

| Key | Meaning | Best practice |
|---|---|---|
| `custom_format_groups` | TRaSH CF bundles with guide scores; default groups sync automatically for guide-backed profiles | leave the defaults alone unless a group is unwanted |
| `custom_format_groups.skip[]` | Group IDs to opt out of | skip a group only with a reason (e.g. a language bundle you do not need) |
| `custom_format_groups.add[].trash_id` | Extra group to sync | use it for optional groups (`[Optional] Movie Versions`, streaming services) |
| `add[].select` / `.select_all` / `.exclude` | Which CFs of the group to include | `select_all` + `exclude` is the stable way to take a whole optional group |

### Media naming

| Key | Meaning | Best practice |
|---|---|---|
| Sonarr `media_naming.series` | Series folder format | `default` (TRaSH format) |
| Sonarr `media_naming.season` | Season folder format | `default` |
| Sonarr `media_naming.episodes.rename` | Enable episode renaming | `true` once the naming is right |
| Sonarr `media_naming.episodes.standard` / `.daily` / `.anime` | Episode format per release type | `default` for all three |
| Radarr `media_naming.folder` | Movie folder format | `default` |
| Radarr `media_naming.movie.rename` | Enable movie renaming | `true` |
| Radarr `media_naming.movie.standard` | Movie file format | `standard` (the key differs from Sonarr's `default`) |

The valid keys are what `recyclarr list naming sonarr|radarr --raw` prints; any
property left out is not synced, so a hand-maintained format stays untouched.

### Media management

| Key | Meaning | Best practice |
|---|---|---|
| `media_management.propers_and_repacks` | Built-in Proper/Repack preference | `do_not_prefer`: the TRaSH Repack/Proper custom formats decide upgrades, and two mechanisms fighting each other produce replace loops |

### Includes and secrets

| Key | Meaning | Best practice |
|---|---|---|
| `include[].config` | Merge another YAML file into the instance | not used here: the per-host fragments are merged by the deploy, so the result is one auditable file |
| `include[].template` | Include from a provider's `includes.json` | no longer offered by the official provider (v8) |
| `!secret` | Read a value from `secrets.yml` | not used here: the API keys are rendered straight into `/config/recyclarr.yml` (0600) from the vault |

Additional config files are also auto-loaded from `/config/configs/`, and local
include files resolve under `/config/includes/`. Both are unused here, so the
rendered file stays the single source of truth.

## Operations

| Task | Command |
|---|---|
| Preview the planned changes | `docker exec recyclarr recyclarr sync --preview` |
| Sync now | `docker exec recyclarr recyclarr sync` |
| Sync one instance | `docker exec recyclarr recyclarr sync sonarr --instance series_hd` |
| List guide profiles / naming keys | `docker exec recyclarr recyclarr list quality-profiles sonarr --raw`, `... list naming radarr --raw` |
| Follow the daily run | `docker logs -f recyclarr` |

Failure modes worth knowing:

- **`Access to the path '/config/recyclarr.yml' is denied`** — the file is
  written `0600` for `data_user`, so the container must run as
  `data_puid:data_pgid` (the compose template sets it).
- **Nothing changes on a deploy** — the sync is a daily cron job; the next run
  picks the new config up. Run `sync` manually to apply it immediately.
- **A profile appears twice** — the profile was created by hand with a different
  name and is not guide-backed; remove the manual one or point `assign_scores_to`
  at the name that exists.
- **`base_url` changed** — the instance looks new; the state for the old URL is
  dropped and everything is re-synced.
