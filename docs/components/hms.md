# hms

`roles/hms/` (`hms` tag, `roles/hms/tasks/main.yml`): flat per-app task files — `seerr_tasks.yml`, `radarr_tasks.yml`, `sonarr_tasks.yml`, `whisparr_tasks.yml`, `lidarr_tasks.yml`, `prowlarr_tasks.yml`, `bazarr_tasks.yml`, `recyclarr_tasks.yml`, `cleanuparr_tasks.yml`, `flaresolverr_tasks.yml`, `qbittorrent_tasks.yml`, `sabnzbd_tasks.yml`, `jellyfin_tasks.yml`, `audiobookshelf_tasks.yml`, `storyteller_tasks.yml`, `calibre_web_automated_tasks.yml`, `bindery_cwa_tasks.yml`/`bindery_abs_tasks.yml`, `kapowarr_tasks.yml`, `komga_tasks.yml`, `autobrr_tasks.yml`, `navidrome_tasks.yml`, `feishin_tasks.yml`, `subgen_tasks.yml`, `dispatcharr_tasks.yml`, `epg_tasks.yml`, `immich_tasks.yml` (+ optional `sonarr_4k_tasks.yml`/`radarr_4k_tasks.yml`, see the 4K convention in `AGENTS.md`). Linuxserver apps run as `data_puid`/`data_pgid` with named `/config` volumes and mount the shared data root once as `{{ data_path }}:/data` (`/data/media/...`, `/data/downloads/...` — see [Shared data root](#shared-data-root-hardlinks-and-4k-roots)); all attach `hms_net` (+`ingress_net` for Traefik-exposed UIs); the two downloaders keep only `ingress_net`, so the arr apps still reach them by name while the media services stay off their segment. Each arr app (sonarr/radarr/lidarr/whisparr) creates its own `media/<type>` + `downloads/<type>` subdirs (tvshows/movies/music/nsfw) in its task before deploy. `seerr` consumes the shared Postgres (`vault_postgres_seerr_password`; TMDB metadata uses Seerr's built-in API key, no user credential needed). sonarr/radarr/lidarr/prowlarr/whisparr each provision their own API key (in `vault.yml`) injected as `<APP>__AUTH__APIKEY` (Servarr reads it from the environment, overriding config.xml — no manual paste needed; the UI field is read-only), and recyclarr renders the same keys into its config. Jellyfin's transcoding baseline (`nvenc`/`qsv`/`vaapi` per detected backend, HDR tone mapping, segment deletion) is rendered into `config/config/encoding.xml` from `inventory/host_vars/<host>/.config/jellyfin/encoding.yml`, and the `iac` admin API key is created once from `vault_jellyfin_admin_password` and stored in `vault_jellyfin_api_key`. `navidrome` (Subsonic-compatible music server, scans `media/music` read-only, `/data` volume, routed at `https://navidrome.<domain>`) and `feishin` (stateless music-player web client pre-wired to navidrome via `SERVER_URL=https://navidrome.<domain>`) form the music streaming tier. `subgen` (mccloud/subgen, Whisper transcription) generates subtitles for media with no external subs (e.g. `media/nsfw`) in folder-watch mode (`TRANSCRIBE_FOLDERS`, `MONITOR=true`). `dispatcharr` (IPTV & stream management backend, AIO image bundling its own Postgres/Redis, `/data` volume, Traefik UI) imports M3U/Xtream sources and can feed Jellyfin as a live-TV source via HDHomeRun emulation. `immich` is a 4-service stack (server + machine-learning + **in-stack valkey Redis**, `REDIS_HOSTNAME=immich-redis` + **dedicated** vectorchord postgres, NOT the shared db layer; uploads mount at `/data`). `storyteller` requires `STORYTELLER_SECRET_KEY` (generated per host into `vault.yml`, absent env otherwise aborts startup). `sabnzbd`'s public hostname is added to `[misc] host_whitelist` (it refuses proxied requests otherwise) and `[misc] local_ranges` is set to the private ranges plus the CGNAT `100.64.0.0/10` (defining `local_ranges` replaces SABnzbd's RFC1918 auto-detection, and without it SABnzbd treats NetBird/Tailscale peers as external internet access and refuses them). The arr UIs require their own Forms login (`ensure_servarr_auth` reads and PUTs the instance's `/api/<version>/config/host` with its `X-Api-Key` — `v3` for sonarr/radarr/whisparr, `v1` for lidarr — so nothing is stopped and no file is edited; a fresh install is left open (`authenticationMethod: none`) until the first-run wizard has created the admin user, after which `forms` + `enabled` is enforced). `Enabled` (not `DisabledForLocalAddresses`) is required because every request arrives from the private reverse-proxy network, which `DisabledForLocalAddresses` treats as local and skips auth for — no session is enforced and logout has no effect. Their API key is still injected from the vault. Hardware-accelerated components (jellyfin, subgen, immich machine-learning, storyteller) are gated by the **single global `hwaccel_enabled`** switch: when on, each auto-detects the host backend by priority (NVIDIA→AMD→Intel→none) and pulls the matching image variant + device mounts, falling back to the CPU image when no device is found. Per-component `*_hwaccel_backend` / `*_hwaccel_device` overrides support multi-GPU hosts (see [gpu.md](../gpu.md)). qBittorrent may join `macvlan_net` (`qbittorrent_use_macvlan`, default false); when enabled it gets a real LAN IP, so its WebUI is bound to a static ingress_net address (`qbittorrent_ingress_ip`, rendered into `qBittorrent.conf` via `WebUI\Address`) to keep the WebUI Traefik-only and off the LAN. `sabnzbd` carries the same opt-in (`sabnzbd_use_macvlan`, `sabnzbd_macvlan_ip`) with its own `.config/sabnzbd/macvlan-default-route.sh`, so both downloaders can sit on a separate macvlan segment while their UIs stay on `ingress_net`. The macvlan LAN address is auto-assigned by Docker from the macvlan subnet unless pinned with `qbittorrent_macvlan_ip` / `sabnzbd_macvlan_ip` (containers `macvlan_ip`); pin it to an address reserved outside the router's DHCP pool / static assignments to avoid collisions with fixed LAN devices. With macvlan enabled the container also gets `NET_ADMIN` and an operator-owned `.config/qbittorrent/macvlan-default-route.sh` copied to `/custom-cont-init.d/10-macvlan-default-route.sh` (the operator fills the address and gateway) to point the default route at the macvlan gateway, so all egress leaves with the LAN address (the container's `dns` is set to that gateway); a router rule can then keep that address entirely off a transparent proxy. Docker's declarative `gw_priority` network option expresses the same default-gateway choice, but it needs Engine ≥ 28 and a Compose that understands it, so the hook covers older engines. Its WebUI login is a user-overridable vault credential (`vault_qbittorrent_admin_password`, hashed by `roles/helpers/tasks/hash_qbittorrent_password.yml` and rendered as `WebUI\Password_PBKDF2`); because a single-file bind mount breaks qBittorrent's atomic `qBittorrent_new.conf` → `qBittorrent.conf` rename, the rendered config is seeded INTO the `qbittorrent_config` named volume (while the container is stopped, tracked by a checksum marker) rather than bind-mounted, and `[Meta] MigrationVersion` (`qbittorrent_migration_version`) is pinned so a config migration doesn't clear the WebUI credentials. Wired into `playbooks/site.yml` as **Phase 7**.


**Whisparr ecosystem notes**: Recyclarr only supports `sonarr`/`radarr` service types — a `whisparr:` config section is **invalid** (fails the whole config); Whisparr quality sync would require Configarr (experimental, and quality-definition sync unavailable). Cleanuparr **does** support Whisparr v2/v3 (add it in the Cleanuparr UI at `http://whisparr:6969`). Bazarr does **not** support Whisparr and no fork adds it, so Whisparr subtitles are handled by **SubGen** (see above), not Bazarr.


**Bindery per-tool instances** (one bindery per external tool, strict one-to-one): because Bindery's `import.drop_folder` is a **single global path** that can only feed one tool, bindery is deployed as a dedicated instance per consumer — `bindery-cwa` (`bindery_cwa_enabled`, `bindery_cwa_tasks.yml`, external drop into `cwa.ingest_path` so Calibre-Web-Automated ingests the file), `bindery-abs` (`bindery_abs_enabled`, import into the Audiobookshelf library). Storyteller has no Bindery integration and is deployed on its own (see below). Each has its **own independent `apps` entry** (`bindery_cwa`/`bindery_abs`, independent of the target tool's switch), its own named config volume (`bindery_cwa_data`/`bindery_abs_data`), its own media-library subdir (`media/books`/`media/audiobooks`) and a downloads root (`downloads/complete`, the download client's completed folder — SABnzbd appends the per-category subfolder), all created by the playbook. Each stack mounts `/config` (volume) and the shared data root once as `/data`, with `BINDERY_DOWNLOAD_DIR=/data/downloads/<downloads subdir>` and `BINDERY_LIBRARY_DIR=/data/media/<library subdir>` (the external tool's media library, for scan-reconciliation every 6h/manual scan matching dropped files back to Wanted books → Imported); the single mount keeps a drop → library link/move inside one mount point, and `cwa.ingest_path` points at `/data/downloads/cwa-ingest`, the same host dir CWA mounts as `/cwa-book-ingest` for finished ebooks. **`import.mode=external`, `import.drop_folder`, `import.drop_layout`/`drop_link_mode`, `import.drop_pair_gating` and `cwa.ingest_path` are SQLite/web-UI settings, NOT compose env vars** — the compose stack only provides `/config`, `/data` and the `BINDERY_*` env; the user configures the mode after first boot (Settings → General → File Naming; CWA ingest path in Settings → Integrations → Calibre → CWA; pair-gating has no UI: `PUT /api/v1/setting/import.drop_pair_gating` `{"value":"true"}`). For bindery-cwa the handoff is `import.mode=external` + `import.drop_folder=/data/downloads/cwa-ingest` (with `cwa.ingest_path` on the same path), so a finished ebook lands in CWA's ingest folder instead of being written straight into the Calibre library.


Pair-by-pair connection recipes (which container talks to which, credentials, settings, failure modes): [hms-wiring.md](hms-wiring.md).

## Shared data root, hardlinks and 4K roots

Media is one tree: `{{ data_path }}/media/...` (libraries) and `{{ data_path }}/downloads/...` (download-client landing zones). Every container that links or moves a file between a download and a library — `sonarr`, `sonarr-4k`, `radarr`, `radarr-4k`, `lidarr`, `whisparr`, `qbittorrent`, `sabnzbd`, `bindery-cwa`/`bindery-abs` — mounts **`{{ data_path }}:/data` as a single mount** and addresses `/data/media/...` / `/data/downloads/...`.

Why one mount and not two: on Linux `link()` and `rename()` between two separate bind mounts return `EXDEV` even when both are subdirectories of the same filesystem (`ln` fails with "Invalid cross-device link"; `mv` silently degrades to copy+delete and the inode changes). Mounting media and downloads as one mount each therefore makes hardlinks impossible and silently doubles disk usage on every import. Because the paths are also identical in the download client, no Remote Path Mapping is needed.

Mounts that never hardlink stay narrow: `jellyfin` (`media:/media:ro`), `navidrome` (`media/music:/music:ro`), `bazarr` (`data_path:/data`, same paths as the arrs so no path mapping is needed), `subgen` (`media/nsfw`), `immich` (`media/immich:/data`), `calibre_web_automated` (`media/books:/calibre-library` + `downloads:/downloads`), `audiobookshelf` (`media/audiobooks`, `media/podcasts`). `prowlarr`, `flaresolverr`, `seerr`, `recyclarr`, `cleanuparr`, `dispatcharr` and `storyteller` mount no media tree at all.

Root folders (the path each app registers inside its own container):

| Instance | Root folder | Directory on the host |
|---|---|---|
| `radarr` | `/data/media/movies` | `media/movies` |
| `radarr-4k` | `/data/media/movies-4k` | `media/movies-4k` |
| `sonarr` | `/data/media/tvshows` | `media/tvshows` |
| `sonarr-4k` | `/data/media/tvshows-4k` | `media/tvshows-4k` |
| `lidarr` | `/data/media/music` | `media/music` |
| `whisparr` | `/data/media/nsfw` | `media/nsfw` |

The 4K instances share the `/data` mount and are separated **logically**: own config volume, own root folder (`movies-4k`/`tvshows-4k`, created by the playbook as `data_puid:data_pgid` 0770) and own download category of the same name. A misconfigured 4K root folder cannot write into the 1080p library, while the container path stays identical to the other instances so nothing needs Remote Path Mapping. Download-client categories are named after the library directories (`movies`, `tvshows`, `music`, `nsfw`, `movies-4k`, `tvshows-4k`) with save path `/data/downloads/<category>`.

Prowlarr manages indexers for the arr family and the two Bindery instances; it reaches them over `hms_net` by container name and internal port (`http://sonarr:8989`, `http://sonarr-4k:8989`, `http://radarr:7878`, `http://radarr-4k:7878`, `http://lidarr:8686`, `http://whisparr:6969`, `http://bindery-cwa:8787`, `http://bindery-abs:8787`), never through the public hostname. FlareSolverr is Prowlarr's indexer proxy at `http://flaresolverr:8191`.

## Book libraries

- `calibre_web_automated` keeps its Calibre library on the host at `media/books` (bind → `/calibre-library`), with `PUID`/`PGID` pinned to the data identity so new books stay `data_puid`-owned. It is user data and therefore **not** in `backup_named_volumes`.
- `audiobookshelf` runs as `user: data_puid:data_pgid`; an init container chowns the `/config` and `/metadata` volumes on every deploy, and `media/audiobooks` + `media/podcasts` are created by its task.
- `bindery-cwa` reconciles against the real CWA library (`media/books`) and hands finished ebooks to CWA's watcher through a dedicated ingest folder: host `downloads/cwa-ingest` is mounted at `/cwa-book-ingest` (`CWA_INGEST_DIR`) in `calibre_web_automated`, and Bindery writes to the same directory as `/data/downloads/cwa-ingest`. Keep the two paths distinct per container — `bindery-cwa` addresses it through `/data`, CWA through `/cwa-book-ingest`.
- `bindery-abs` reconciles against `media/audiobooks`, which is AudiobookShelf's `/audiobooks`; the integration talks to `http://audiobookshelf` (port 80) with an ABS API key.
- `epg` runs the iptv-org EPG generator (`ghcr.io/iptv-org/epg`, pinned by digest) to build an XMLTV guide at `https://epg.<domain>/guide.xml` (internal `http://epg:3000/guide.xml`); it keeps the guide in the `epg_public` volume and is the EPG source for Dispatcharr. It is optional and not backed up (regenerable). Two grab modes, chosen by the generated guide list at `.cache/iptv/<host>/epg/channels.yml`: when it is empty the grab follows `apps.hms.epg.sites` (comma-separated names from iptv-org's `SITES.md`, optionally narrowed by `epg_lang`); a non-empty list renders `channels.xml` into the stack directory, mounts it read-only at `/epg/public/channels.xml`, and drops `SITES` so only the listed `{xmltv_id, site, url, lang}` entries are grabbed. `epg_cron` sets the refresh schedule and `epg_days` the guide window (`epg_max_connections` bounds concurrent requests). Channel ids match iptv-org playlists' `tvg-id`, so Dispatcharr auto-matches the sites it covers. Before each daily refresh, `epg-guide-dedupe.py` removes programme lines that repeat the same channel, start, stop and title; it skips a guide that is recent or lacks its closing `</tv>`, so it never races a running grab.
- `kapowarr` manages a comic library at `media/comics` (mounted as `/comics`) with its state in the `kapowarr_db` volume (`/app/db`) and downloads staged in `downloads/kapowarr` (`/app/temp_downloads`); it is routed at `https://kapowarr.<domain>` and reads comics through its own volume/key search, not Prowlarr.
- `komga` (comic/manga server) serves the same `media/comics` library at `/data` (`https://komga.<domain>`, LAN/VPN only) with its state in the `komga_config` bind-backed named volume at `{{ data_path }}/komga/config`, owned by `data_puid`/`data_pgid` so the container runs unprivileged.
- `autobrr` watches indexer IRC announce channels (and Torznab/RSS feeds) and pushes matching releases into qBittorrent/SABnzbd or the arr apps by container name over `hms_net`; state lives in the `autobrr_config` volume, and it is routed at `https://autobrr.<domain>`.
- `storyteller` runs standalone: it keeps its state (library DB, uploads) in the `storyteller_data` volume and mounts `media/storyteller` at `/media/storyteller` and `downloads/storyteller` at `/downloads/storyteller` for books uploaded from the UI or copied onto the host, so there is no Bindery instance driving it. The image's file-writing worker runs as uid `storyteller_uid` (1000), so both host folders are owned by that uid with the data group (`data_pgid`) and mode `2770`: the worker can read/write them and the shared data identity keeps group access, with new files inheriting the data group.

## Dispatcharr: playlists, the guide and reproducible channel state

The deploy provisions Dispatcharr's sources through its API; the UI path
(**M3U & EPG Manager**, with *M3U Accounts* and *EPGs* panels) remains for
inspection and manual overrides. An iptv-org playlist is a **plain `.m3u` file
URL**, not an Xtream Codes server (`Account Type: STD`); choosing `XC` makes
Dispatcharr call `<url>/player_api.php`, which a static playlist answers with
404.

A stream the sync leaves without a channel is either given a channel (when its
`tvg_id` has none) or deleted in the same refresh, so an account's stream list
tracks what is in use instead of accumulating orphan rows.

A fresh host creates **one M3U account per provider** declared in `sources.yml`
(with `playlist`), named after that provider — `iptv-org` here. The account is
created by the deploy's account task (or by `dispatcharr_refresh.py` on a host
whose refresh runs from a calendar) from the same manifest; no other account is
produced by the project. An account created by hand is outside the managed set
and is left untouched.

**Sources, providers and profiles.** `.config/dispatcharr/sources.yml` declares
each upstream M3U provider and its profile. Each provider names a `playlist` file
(or a remote `url`), the `profile` that receives its auto-synced channels, and an
optional `auto_sync` flag. The deploy renders each playlist to a static M3U,
creates or updates the Dispatcharr M3U account, ensures the profile exists,
enables auto channel sync on the account's groups, assigns those groups to the
profile, and refreshes the account. Unchanged content is not re-uploaded, and
profile membership is reconciled on refresh. A row that duplicates a declared
`tvg_id` is merged into the non-auto-created row (its streams absorbed) and
deleted, so the base profile never carries two channels for one guide id.

Each provider carries **one base playlist**
(`iptv-org/playlists/playlist-full.yml`) and a set of **lineup profiles**
generated per country and category, in a directory per provider
(`.config/dispatcharr/<provider>/`; the generated playlists live under its
`playlists/` subdirectory). Jellyfin consumes the profile
it needs, for example `http://dispatcharr:9191/output/m3u/iptv-org.US.News` and
the matching `/output/epg/...` URL (same `hms_net`), or the equivalent Traefik
URLs; `iptv-org` serves the full base set (the dot separator needs no
percent-encoding).
`<provider>/playlist-policy.yml` and `<provider>/stream-overrides.yml` are the
operator inputs; the deploy generates the provider metadata, playlists and
lineup manifest under `.cache/iptv/<host>/<provider>/`. Regenerate them by hand
with `HOST=<host> scripts/apps/iptv.sh metadata` and `playlists`. The generator follows the
iptv-org categories: `country_lineups` (`all` or a list, the rest in
`Others`) selects the country lineups, `country_category_lineups` (the
`countries` to expand and the `categories` to keep in them) narrows the
country/category ones — next to the base
`playlists/playlist-full.yml` and the `lineups.yml` manifest. `lineups_file` on
the provider in `sources.yml` maps a lineup key to each playlist; the deploy
prefixes the key with the provider name and dots (`iptv-org.US.News`), enables
exactly those channels in the profile, and recreates the profiles in name order
when the set changes so Dispatcharr lists them alphabetically. Only the
provider's own `<provider>` and `<provider>.*` profiles are managed; a profile
created in the UI under another name is left alone. A profile is a filtered
view over the same channels (numbers and guide shared, no duplicate streams); loading a lineup as its own M3U account would import nothing because
Dispatcharr keys a stream by its URL. The output endpoints use the channel's
stable `tvg_id` as the guide id (the output-id patch below changes Dispatcharr's
`channel_number` default); `?tvg_id_source=channel_number` restores the numeric
ids. Reload the playlist **and** the guide in the client: an old playlist paired
with a new guide maps channels by shifted channel numbers and shows one
channel's programmes under another.
Every channel name carries its country code in brackets in front of the
upstream name (`[US] Aneflix Live`), taken from a country named at the start or
end of the channel name (`NTD TV Canada` → `[CA]`), then the channel id's feed
(`RTRPlaneta.ru@US` → `[US]`), and otherwise the catalog country, with upstream
names left untouched; the generated playlists are sorted alphabetically by
country code and then channel name, with a matching `chno` so Dispatcharr
numbers the channels 1..N in that order. The policy's `country_overrides`
pins the code per `tvg_id` for a brand that carries a country word without
belonging to that country (a US channel named `... China`); an id the catalog
does not carry, or a code it does not use, fails the run. Jellyfin has no
channel-group or country filter, so the profile its tuner points at is the
filter. A stack rebuilt
without its `dispatcharr_data` volume converges the providers, profiles and
channels from these files without re-adding channels one by one.

**Unplayable stream hosts.** Two policy knobs in
`<provider>/playlist-policy.yml` decide what happens to a stream the proxy cannot
play; both match the host itself and every subdomain, and a channel keeps its
remaining `alt_urls` (it leaves the lineups only when none is left).

`exclude_stream_hosts` drops a host outright, before the playlists are written.
`hls_relaxed_hosts` keeps the stream and hands its channel a dedicated stream
profile instead: amagi's beacon variant playlists list segment URLs without a
file extension (`.../beacon/<id>?bcn=1&...`), which the bundled ffmpeg refuses
(`is not in allowed_segment_extensions`), leaving the input without streams — the
proxy then logs `Failed to set value '0' for option 'map'` and serves nothing.
`-extension_picky 0 -allowed_extensions ALL` plays those sources, but the options
are HLS-only: on a plain MPEG-TS input ffmpeg aborts with `Option extension_picky
not found`, so they cannot go into the default profile. The refresh therefore
keeps an unlocked `FFmpeg (HLS)` profile whose parameters mirror the built-in
`FFmpeg` profile with those two input options, and assigns it only to a channel
whose whole stream chain is HLS and touches a relaxed host; a channel that
carries a plain MPEG-TS source keeps the default. The panel's own
`could_not_dispatch` slate is ignored when deciding. Measured first bytes on
`playouts.now.amagi.tv` are 22-31 s, which is why `stream_startup_timeout`
defaults to 40 s.

A host that stops resolving is not excluded by hand. `<provider>/host-health.yml`
records one DNS confirmation per host per run (`scripts/apps/iptv.sh health`, and
the host refresh on every run); the queries go to a public DoH endpoint, so a
local resolver or filter list cannot mark a live host dead. An answer of "no
address" adds a miss, a reply resets it, and a temporary failure neither counts
nor clears. `<provider>/dead-hosts.txt`
lists the hosts with `dead_host_confirmations` misses (default 3) and the
playlist generator drops those URLs like an exclusion; a host that comes back
leaves the file on the next run. A run in which most hosts answer "no address" is
refused as a resolver outage, so it can never accumulate confirmations towards a
deletion.

**Fallback streams.** A channel entry may declare `alt_urls`: further stream
URLs for the same channel, tried after the primary one. Dispatcharr keys a
stream by its URL, so an alternate cannot ride in the M3U import — each extra
entry would become a second channel. The deploy instead creates the alternates
as streams and attaches them to the existing channel after its primary, which
lets Dispatcharr fail over when the primary is dead or unreachable.
`scripts/dispatcharr_failover.py` (run by `dispatcharr_failover_tasks.yml`
after the sources) is idempotent: it reuses a stream that already carries the
URL, names the ones it creates `<channel> (backup)`, keeps the primary first,
and detaches a backup whose URL the playlist no longer declares. Each channel
keeps at most `dispatcharr_failover_max_streams` streams in total (default 3:
the primary plus two alternates), in declaration order, so a long upstream
list cannot multiply the time a tune spends on a dead source before reaching a
working one.
`metadata.yml` is regenerated from upstream, so the alternates have to be part
of that pipeline (or re-applied) to survive a refresh.

**Stream overrides.** `<provider>/stream-overrides.yml` pins a channel's stream
when the catalog's own sources are dead, unreachable from the host's network, or
DRM-protected. An entry is one URL, a list of URLs, or a mapping:

```yaml
overrides:
  CCTV6.cn@SD:
    - http://198.51.100.10/live/cctv6.m3u8
  CCTV6.cn@HD:
    streams:
      - http://198.51.100.10/live/cctv6.m3u8
    replace: true
  CCTV6.cn:
    streams:
      - http://198.51.100.10/live/cctv6.m3u8
    reason: "catalog source returns 404"
    verified_at: "2026-01-01"
    review_after: "2026-04-01"
    expected_name: "CCTV-6"
    expected_group: "Movies"
    aliases: ["CCTV6.cn@SD"]
```

The pins are applied after the dead/excluded-host filter, keep their declared
order (the first is the primary and the rest become `alt_urls` fallbacks), and
survive the metadata refresh. A key is an exact `tvg_id` or a channel id without
its feed, which resolves to the catalog's main feed; `aliases` lists earlier
`tvg_id` values so a feed rename keeps the pin attached. `replace: true` drops
the catalog streams instead of keeping them behind the pins, and
`fallback_to_original` (default true) keeps the catalog streams when an audit
found every pin dead; set it false to fall through to the slate.

The lifecycle fields are operator documentation and audit input: `reason`,
`verified_at`, `review_after` (an ISO date; a passed date still applies the pin
but is reported), `expected_name` and `expected_group` (catch a `tvg_id` reused
for another channel). Only HTTP(S) URLs are accepted, so a typo cannot silently
pin nothing.

**Two behaviours, one file.** `scripts/apps/iptv.sh playlists` is the validation
path: it fails on a pin that does not resolve (an operator typo or a feed that
left the catalog), so `OVERRIDES_STRICT=0` skips it instead. The host refresh is
the runtime path: it always skips an unresolvable pin with a warning, because a
stale pin must not stop the daily update of every other channel. Both write
`<provider>/stream-overrides-report.yml` with the run's `applied`, `resolved`,
`missing`, `ambiguous`, `expired`, `identity_changed`, `dead_pins` and
`fallback_to_original` entries.

**Override audit.** `HOST=<host> scripts/apps/iptv.sh audit-overrides` checks
every pin against the current `metadata.yml` and writes
`<provider>/stream-overrides-audit.yml`; it exits non-zero on a missing or
ambiguous pin, an identity drift or (with `PROBE=1`) a pinned URL that `ffprobe`
cannot read. `FAIL_EXPIRED=1` also fails a passed `review_after`. The deploy
stages the audit next to the pins, so the refresh skips the dead URLs and lists
a `replace` pin with no live URL under `fallback_to_original`.

**Radio and guide pins.** `playlist-policy.yml` carries two operator lists next
to the stream pins. `radio_channels` names audio-only `tvg_id`s: the refresh
keeps an `FFmpeg (Radio)` stream profile that adds a synthetic black video track
to the stream audio and assigns it to those channels, because the live proxy
buffers MPEG-TS chunks and an audio-only chain never fills that buffer.

**Shared stream URLs.** A URL that appears under several playlist entries is
assigned to one channel: the entry that would otherwise have no stream first,
then the higher feed quality; the others keep their alternates. Dispatcharr keys
a stream by URL, so an unresolved duplicate makes one channel lose its source or
take over another channel's backup. Operator pins are applied after this step
and are not deduplicated.

**Output ids.** The pinned Dispatcharr image defaults the M3U/EPG output id to
the mutable channel number, so the stack starts the image through
`output-ids/entrypoint.py`, which applies `apply_output_ids.py` and sets
`tvg_id_source` to the stable `tvg_id` in both outputs.
`?tvg_id_source=channel_number` restores the numeric ids. The patch is tied to
the pinned image version; a version bump makes the deploy's verify step fail
with the patch path. Remove it once the upstream default is stable.

**EPG download race.** The upstream image has no lock in `fetch_xmltv`, so a
scheduled source refresh and the per-channel program tasks can download the same
source at once. The refresh script warms a missing or truncated cache before the
channel sync, so the channel-sync herd does not start; a genuinely concurrent
source refresh remains an upstream issue.

**Metadata.** `HOST=<host> scripts/apps/iptv.sh metadata` rebuilds `<provider>/metadata.yml`
from the iptv-org API (`channels`, `streams`, `feeds`, `guides`, `logos`,
`languages`, `countries`, `categories`, `blocklist`), dropping the excluded
categories, closed channels and blocklisted ids. An iptv-org feed is a channel
of its own — it carries its own language, broadcast area and guide, and
`tvg_id` is `<channel>@<feed>` — so one entry is written per channel/feed with
every stream kept under `streams`. A feed id that names a country sets the
entry's country: the single `c/<ISO>` scope of its `broadcast_area`
(`AXNAsia.sg@Taiwan` → TW, `CartoonNetwork.us@East` → US), while a feed that
covers several countries or only a region/subdivision (`r/HISPAM`) keeps the
channel's country. The playlist generator then orders a channel's
streams by domain host, declared quality, and absence of the `Geo-blocked`
label, takes the first as the primary and the rest as `alt_urls`.

**Honk routing.** `HOST=<host> DEFAULTS=<path>/00-default-routing.dae scripts/apps/iptv.sh routing`
turns each provider's metadata into a honk (dae) routing fragment, written next
to the rest of the operator data under `.config/dispatcharr/honk/`
(`22-iptv-routing.dae` plus further `2*` chunks when there is a single provider,
`22-iptv-routing-<provider>.dae` otherwise, with `iptv-routing-exclude.txt`,
`iptv-shared-hosts.txt`, `iptv-direct-hosts.txt`, `iptv-group-hosts.txt` and
`iptv-guide-hosts.txt`); the
fragments are then copied into the OpenWrt
project's `.config/honk/` for deployment. The generator lives here because this
project owns the metadata the rules are derived from.

One rule decides every stream host. A host used by channels of **one** country
takes that country's group; `CN` has no proxy group, so its channels resolve
through `alidns` and route `direct` — and a host that **any** CN channel uses
stays `direct` even when other countries share it, because a CN source reached
through a foreign exit fails; a country the router declares no group for
keeps the fragment's HK fallback and is never named. The groups the router
declares (`googledns_<cc>` upstreams in `00-default-routing.dae`) are the only
ones emitted, and `--resolve` (or `--resolve-all-urls`) follows the catalog URLs
and adds the redirect/variant/segment hosts to the same group, keeping the
catalog mapping when a probe fails.

A host used by channels of **more than one** country takes one shared group
(`--shared-group`, default `IPTV`) instead: the router only sees the destination
host, not the URL path, so such a host cannot be split per channel. That group is
a `policy: select` group in the router's `subscription.dae` — pick a node there
and both the stream and its DoH query leave through it, because
`00-default-routing.dae` declares `googledns_iptv -> IPTV`; switching the
selection moves the DNS egress with the traffic, so GeoDNS/CDN answers stay
consistent with the exit (allow for the resolver cache). It carries the
cross-region brands (Pluto, MTV, ...).
cross-region brands (Pluto, MTV, ...).

Guide sites are routed by `iptv-guide-hosts.txt` (`<host> <GROUP>`), not by the
shared `IPTV` group: the guide grab runs unattended, so it must not depend on a
manual node selection. Each site is seeded with the country group serving most
of its channels, and a group the router does not declare falls back to `US`.
Test a site from the pinned group and adjust its line when the site answers
there (or is blocked); the fragment follows the pin.

`.config/dispatcharr/honk/iptv-direct-hosts.txt` pins hosts (or `*.suffix`
families) to `direct` for targets that only exist at playback time, such as the
per-channel hosting IPs a CCTV-style GSLB answers behind
`192.0.2.10:98/gslb/…`.

`.config/dispatcharr/honk/iptv-shared-hosts.txt` pins hosts and `*.suffix`
families to that group independently of the catalog scan (rendered as
`full:`/`suffix:` rules with the matching `qname`), because some brands only
reveal their real CDN host after a redirect: `jmp2.uk` answers 302 to
`ipv4.pluto.tv` with a session JWT bound to the client IP, so the redirector, the
playlist host and the `*.plutotv.net` segment hosts all have to leave through the
same node.

`.config/dispatcharr/honk/iptv-group-hosts.txt` pins a host (or `*.suffix`
family) to one explicitly named group, overriding both rules above: one
`<host|*.suffix> <GROUP>` line per entry. The group must be a declared
`googledns_<group>` upstream (or `direct`), so a typo fails the generator run.
Use it when the shared group reaches the rest of a host's channels but not a
country-restricted one, e.g. an AE-only channel on a CDN that also carries open
Arabic feeds: the whole host moves to `AE`.

**XC clients.** A declared `xc_users` entry becomes a Standard panel user; a
player authenticates with that username and its `xc_password` (not the UI
password), which is kept in `vault_dispatcharr_xc_password`. The deploy generates
a password only when neither the vault nor the panel account has one: an account
that already carries an `xc_password` is adopted into the vault, so a rewritten
vault never invalidates players that are already configured. Only changing the
value in the vault rotates the credential; the deploy then reports the affected
users, and every player must be updated. Dispatcharr throttles failed credential
attempts per client IP (10 per minute on the pinned image) into a one-minute
lockout and a single HIGH inbox notice; the offending IP is listed under
**Stats → System Events** (`login_failed`, reason `XC auth rate limited`).

**Client playlist refreshes.** Dispatcharr renders every channel name, guide
`<display-name>` and HDHR `GuideName` from the channel row, so a renamed channel
reaches every client surface as soon as the row changes. A player that caches
its channel list keeps the old labels until it refetches: an Xtream source
refetches through `player_api.php`, an M3U source needs a manual playlist
reload, and a guide-only refresh does not rename channels. A player that never
requests `player_api.php`/`/output/m3u` after a rename (`docker logs dispatcharr`
shows only `/live/...` playback) is replaying its local copy; remove and re-add
the source in the app, or force its playlist reload.

**Referer proxy.** Streams that reject a request without a `Referer` are served
through the `nginx-iptv` container (`nginx-iptv`) on `hms_net`. The operator
owns the host→Referer map at
`inventory/host_vars/<host>/.config/nginx-iptv/referers.yml`; the playlist
generator rewrites every matching URL to `http://nginx-iptv/<id>/<rest>` and
writes `referer-proxy.json`, so Dispatcharr uses the proxy without separate
header configuration. Relative HLS segments stay behind the
proxy; absolute URLs in the manifest are rewritten. The container is not
published on the LAN: Dispatcharr's Proxy/FFmpeg path fetches through it. A
mapping can set `sni: false` for an edge that drops the handshake on its own
name but serves the property from the default certificate, and `redirects` to
rewrite a `Location` header from another mapping (an upstream short link that
answers with a proxied host). It adds only a Referer; token/signature refresh,
DRM, login/session, anti-bot and non-HTTP protocols are out of scope.

**Cloudflare.** One `flaresolverr` container is shared by Prowlarr and
`flaresolverr-dispatcharr-bridge`. The bridge caches the resulting
cookies/User-Agent per host and `nginx-iptv` injects them through an internal
`auth_request`. The operator settings live in
`.config/flaresolverr/settings.yml`; `clients/dispatcharr.yml` is the host
allowlist (no `sonarr.yml`: Sonarr does not call FlareSolverr, Prowlarr owns
indexer Cloudflare). A `cf: true` mapping also names a `solve_path`, so the
bridge fetches the manifest rather than the bare host. A split solver was
measured: 4 concurrent solves were equal, but 8 concurrent took about 48s on
one container versus about 16s on two; the single container is the chosen
footprint trade-off. Header injection cannot beat a host that binds
`cf_clearance` to the browser TLS/JS fingerprint; that needs a full
browser-fetch proxy.

**Guide.** When `apps.hms.epg.enabled` is on, the deploy creates the `epg` XMLTV
source pointing at `http://epg:3000/guide.xml` (same `hms_net`) before the M3U
accounts. `epg_janitor` is the sole matcher: its `auto_match` action assigns
entries by name/callsign within the `epg` source, and a channel the guide does
not cover keeps no EPG assignment, so Dispatcharr's built-in dummy programmes
apply. It validates every declared
grab site against the running image and fails with the unsupported names, so a
site the image cannot load cannot silently stop the guide. `playlist-policy.yml`
keeps an `epg_exclude_sites` list for site slugs the pinned image does not ship;
the generator drops those channels from `epg/channels.yml`, so a newer catalog
entry cannot fail the deploy until the image catches up. After the deploy, a
missing or stale guide with no grab running, or a guide carrying fewer than three
quarters of the declared channels, fails the deploy with the guide path and the
channel count.

Dispatcharr only parses programme data for guide entries mapped to a channel.
`epg_janitor`'s `auto_match` action assigns entries by name/callsign within the
`epg` source; a channel the guide does not cover keeps no assignment, and a guide
entry without programme data is not assigned (`allow_epg_without_programs:
false`). Both are retried on the next scheduled pass, so a guide that is still
filling is not cleared permanently. The guide's channel list is generated at
`.cache/iptv/<host>/epg/channels.yml`; when it is empty the grab follows
`apps.hms.epg.sites` (comma-separated names from iptv-org's `SITES.md`, optionally
narrowed by `epg_lang`). A non-empty list renders `channels.xml` into the stack
directory, mounts it read-only at `/epg/public/channels.xml`, and drops `SITES`.

**Manual fallback.** If a channel is added in the UI instead, mirror it back
into the matching playlist; otherwise it disappears when the stack is rebuilt
from scratch. Exact channel numbering, per-profile overrides and manual EPG
overrides are UI-owned state in the `dispatcharr_data` volume, which the backup
scheme archives. Streams are regenerable from the playlists; the volume is what
preserves hand-tuned lineup metadata.


## Dispatcharr plugins: provisioning and the recommended set

`apps.hms.dispatcharr.install_plugins` is the single source of truth for the
plugin set. The deploy reads the plugins actually installed in Dispatcharr,
installs (or downgrades) every declared plugin to the exact release pinned in
`roles/hms/vars/main.yml` (`dispatcharr_plugin_versions`), SHA256-verifies it,
reloads the registry and applies the optional `enabled` switch, then uninstalls
every installed plugin that is not in `install_plugins`. The reconciliation is
idempotent: an absent plugin is installed, an unexpected one is removed, and a
plugin already at its pin is left alone. Uninstalling a plugin only removes its
code; its operator settings in `plugins.yml` are never rewritten.

The optional `host_vars/<hostname>/.config/dispatcharr/plugins.yml` supplies the
settings to merge into the plugin rows (`settings` JSONB, keyed by the plugin
slug); release pins stay in `roles/hms/vars/main.yml`. Its absence means the app
defaults stay untouched. Only entries for plugins that are actually installed
are read; settings for a plugin outside `install_plugins` are ignored. Only
plugins whose `plugin.json` declares `fields` can be provisioned this way; the
others keep their own storage and are listed with `settings: {}`.

Recommended set for an iptv-org/IPTV deployment (the rest duplicate each other or
target paid providers):

| Plugin | Why |
|---|---|
| `epg_janitor` | the single EPG matcher: name/callsign scoring scoped to the `epg` source at confidence 95, plus guide scanning, heal and the source-freshness watchdog |
| `could_not_dispatch` | shows a slate instead of a black screen when every stream of a channel is dead; the deploy hands it the service-account API key, so a channel returns to its stream once one answers |

`epg_janitor` is the only EPG matcher. It runs these actions on the cron
schedules from `plugins.yml` (`schedules` is deploy glue, not a plugin field):

| Knob | Default | Action |
|---|---|---|
| `watchdog` | `0 */6 * * *` | refresh an EPG source whose guide is near its horizon |
| `auto_match` | `30 */6 * * *` | `apply_auto_match`, one pass every six hours |
| `scan_missing` | `0 7 * * *` | read-only `scan_missing_epg` over a 12-hour window |
| `remove_bad_epg` | `""` | destructive: clears the EPG binding of every channel the last scan found empty |
| `heal_dry_run` | `""` | read-only heal preview |
| `heal_apply` | `0 8 * * *` | heal assignment, daily |

An empty value removes that Beat task. Auto-match validates programme data
(`allow_epg_without_programs: false`) and only searches the `epg` source, so a
guide entry without programmes is never assigned; those channels fall back to
Dispatcharr's dummy EPG. Because auto-match rewrites assignments by name, it is
the sole matcher: do not run a second exact `tvg_id` pass beside it.

Redundant for this deployment: `lineuparr` (needs a provider lineup),
`channel_maparr`/`automap_channelarr` (overlap with Dispatcharr's built-in Auto
Channel Sync), `underfed` (overlaps the proxy failover), `channel_name_cleaner`
(names are cleaned by the generator), `stream_mapparr` (stream selection is
part of the generated playlists), `epg_and_sports_editor` (overlaps the EPG
matching and cleanup).

`could_not_dispatch`'s in-use list is drawn on the optional second card
(`media_source_full` in the plugin settings), so `show_in_use` has no effect
while the deploy renders a single card.

### Proxy health timings

Dispatcharr's proxy decides on its own when a stream is dead and the channel
fails over to the next stream in its chain, ending on the `could_not_dispatch`
slate. Its health clock is what makes a channel disappear right after tuning in:
the upstream defaults abort a freshly opened stream after 8 s without data
(`stream_startup_timeout`), while the free HLS sources of this lineup need far
longer before they emit their first frame — measured on the deployed host:
15-22 s on the Rakuten/3ABN sources, 22-31 s on amagi's beacon playlists, 5.9 s
on a fast one. Every one of
those slow starts was aborted at exactly 8.0 s, the channel flipped to the slate,
and the plugin's recovery sent it back 30 s later into the same clock.

The deploy therefore provisions three timings into Dispatcharr's
`proxy_settings` group (other keys in that group stay operator-owned and are
preserved):

| Knob (`apps.hms.dispatcharr.*`) | Default | What it governs |
|---|---|---|
| `stream_startup_timeout` | `40` | seconds without data on a new connection before the next stream is tried |
| `connection_timeout` | `20` | seconds without data on a running stream before it counts as unhealthy |
| `buffering_timeout` | `20` | seconds of stalled playback before failover |

The trade-off is the other direction: a genuinely dead channel now walks its
whole stream chain before the slate appears, so the wait before the card grows
with `stream_startup_timeout` times the number of streams in the chain. Lower
the knobs for providers that answer fast; keep them above the slowest source of
the lineup. The current values are only written when they differ from the panel,
so a UI edit is corrected on the next deploy — override the knob in
`apps.yml` instead of editing the panel.
