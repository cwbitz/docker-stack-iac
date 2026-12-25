# hms

`roles/hms/` (`hms` tag, `roles/hms/tasks/main.yml`): flat per-app task files — `seerr_tasks.yml`, `radarr_tasks.yml`, `sonarr_tasks.yml`, `whisparr_tasks.yml`, `lidarr_tasks.yml`, `prowlarr_tasks.yml`, `bazarr_tasks.yml`, `recyclarr_tasks.yml`, `cleanuparr_tasks.yml`, `flaresolverr_tasks.yml`, `qbittorrent_tasks.yml`, `sabnzbd_tasks.yml`, `jellyfin_tasks.yml`, `audiobookshelf_tasks.yml`, `storyteller_tasks.yml`, `calibre_web_automated_tasks.yml`, `bindery_cwa_tasks.yml`/`bindery_abs_tasks.yml`, `kapowarr_tasks.yml`, `komga_tasks.yml`, `autobrr_tasks.yml`, `navidrome_tasks.yml`, `feishin_tasks.yml`, `subgen_tasks.yml`, `dispatcharr_tasks.yml`, `epg_tasks.yml`, `immich_tasks.yml` (+ optional `sonarr_4k_tasks.yml`/`radarr_4k_tasks.yml`, see the 4K convention in `AGENTS.md`). Linuxserver apps run as `data_puid`/`data_pgid` with named `/config` volumes and mount the shared data root once as `{{ data_path }}:/data` (`/data/media/...`, `/data/downloads/...` — see [Shared data root](#shared-data-root-hardlinks-and-4k-roots)); all attach `hms_net` (+`ingress_net` for Traefik-exposed UIs); the two downloaders attach only `ingress_net` normally, or only `macvlan_net` when `use_macvlan` is enabled (never both; they have no Traefik labels in macvlan mode). Each arr app (sonarr/radarr/lidarr/whisparr) creates its own `media/<type>` + `downloads/<type>` subdirs (tvshows/movies/music/nsfw) in its task before deploy. `seerr` consumes the shared Postgres (`vault_postgres_seerr_password`; TMDB metadata uses Seerr's built-in API key, no user credential needed); after Jellyfin deploys, the deployment onboards Seerr through `POST /api/v1/auth/jellyfin` with the Jellyfin admin login (`jellyfin_admin_username` / `vault_jellyfin_admin_password`) against `http://jellyfin:8096`, syncs and enables all Jellyfin libraries, and calls `POST /api/v1/settings/initialize` when the instance is not yet initialized. sonarr/radarr/lidarr/prowlarr/whisparr each provision their own API key (in `vault.yml`) injected as `<APP>__AUTH__APIKEY` (Servarr reads it from the environment, overriding config.xml — no manual paste needed; the UI field is read-only), and recyclarr renders the same keys into its config. Jellyfin's transcoding baseline (`nvenc`/`qsv`/`vaapi` per detected backend, HDR tone mapping, segment deletion) is rendered into `config/config/encoding.xml` from `inventory/host_vars/<host>/.config/jellyfin/encoding.yml`, its startup wizard is completed by the deploy with `jellyfin_admin_username` (`apps.hms.jellyfin.users.admin.username`, default `admin`) and `vault_jellyfin_admin_password` (empty = generated once), and the `iac` admin API key is created once from that login and stored in `vault_jellyfin_api_key` (via the `MediaBrowser` `Authorization` header; Jellyfin 12 ignores the legacy `X-Emby-*` headers, and its in-place DB migration needs one full library scan afterwards). `navidrome` (Subsonic-compatible music server, scans `media/music` read-only, `/data` volume, routed at `https://navidrome.<domain>`; its first administrator is created through `/auth/createAdmin` from `vault_navidrome_admin_password` and `navidrome_admin_username` — `apps.hms.navidrome.users.admin.username`, default `admin` — while the database has no users, so no first-run setup is needed and an existing administrator password is not overwritten) and `feishin` (stateless music-player web client pre-wired to navidrome via `SERVER_URL=https://navidrome.<domain>`) form the music streaming tier. `subgen` (mccloud/subgen, Whisper transcription) generates subtitles for media with no external subs (e.g. `media/nsfw`) in folder-watch mode (`TRANSCRIBE_FOLDERS`, `MONITOR=true`). `dispatcharr` (IPTV & stream management backend, AIO image bundling its own Postgres/Redis, `/data` volume, Traefik UI) imports M3U/Xtream sources and can feed Jellyfin as a live-TV source via HDHomeRun emulation; `apps.hms.dispatcharr.uwsgi_workers` / `celery_max_workers` cap the AIO's worker pools and `mem_limit` bounds the container for the full M3U refresh. `immich` is a 4-service stack (server + machine-learning + **in-stack valkey Redis**, `REDIS_HOSTNAME=immich-redis` + **dedicated** vectorchord postgres, NOT the shared db layer; uploads mount at `/data`). Its first administrator is created at deploy through `POST /api/auth/admin-sign-up` from `app_admin_email` and `vault_immich_admin_password` while no administrator exists. `storyteller` requires `STORYTELLER_SECRET_KEY` (generated per host into `vault.yml`, absent env otherwise aborts startup) and creates its first local administrator in `storyteller.db` from `storyteller_admin_username` (`apps.hms.storyteller.users.admin.username`, default `admin`), `app_admin_email` and `vault_storyteller_admin_password` (empty = generated once) while the database has no users; existing accounts are left untouched. `sabnzbd`'s public hostname is added to `[misc] host_whitelist` (it refuses proxied requests otherwise) and `[misc] local_ranges` is set to the private ranges plus the CGNAT `100.64.0.0/10` (defining `local_ranges` replaces SABnzbd's RFC1918 auto-detection, and without it SABnzbd treats NetBird/Tailscale peers as external internet access and refuses them); its WebUI login is `sabnzbd_admin_username` (`apps.hms.sabnzbd.users.admin.username`, default `admin`) with `vault_sabnzbd_admin_password` written into `[misc] username`/`password` (encoded when needed) while the container is stopped. Radarr supports native OIDC (`apps.hms.radarr.oidc_enable`; the only allowed identity is the Authentik SSO user `uid`, and the local Forms login is replaced — recovery is editing `/config/config.xml` or switching `AuthenticationMethod` back to `Forms` through the API); Sonarr 4.0.20 has no OIDC enum yet and keeps the Forms login. The arr UIs otherwise require their own Forms login (`ensure_servarr_auth` reads and PUTs the instance's `/api/<version>/config/host` with its `X-Api-Key` — `v3` for sonarr/radarr/whisparr, `v1` for lidarr/prowlarr — so nothing is stopped and no file is edited; when the desired login probe fails it puts `forms` + `enabled` together with `servarr_admin_username` and `servarr_admin_password`, creating or updating the local administrator from the vault, and an already-working vault login is left untouched). `Enabled` (not `DisabledForLocalAddresses`) is required because every request arrives from the private reverse-proxy network, which `DisabledForLocalAddresses` treats as local and skips auth for — no session is enforced and logout has no effect. Their API key is still injected from the vault. Hardware-accelerated components (jellyfin, subgen, immich machine-learning, storyteller) are gated by the **single global `hwaccel_enable`** switch: when on, each auto-detects the host backend by priority (NVIDIA→AMD→Intel→none) and pulls the matching image variant + device mounts, falling back to the CPU image when no device is found. Per-component `*_hwaccel_backend` / `*_hwaccel_device` overrides support multi-GPU hosts (see [gpu.md](../gpu.md)). qBittorrent may use `macvlan_net` (`qbittorrent_use_macvlan`, default false); when enabled the container attaches only `macvlan_net` (no `ingress_net`, no Traefik labels) and gets a real LAN IP, with `qbittorrent_webui_address` resolving to the macvlan address (rendered into `qBittorrent.conf` via `[WebUI] Address`); otherwise it is ingress-only and its UI is Traefik-served. `sabnzbd` carries the same opt-in (`sabnzbd_use_macvlan`, `sabnzbd_macvlan_ip`) with its own `.config/sabnzbd/macvlan-default-route.sh`, so both downloaders are single-homed on the separate macvlan segment when enabled. The macvlan LAN address is auto-assigned by Docker from the macvlan subnet unless pinned with `qbittorrent_macvlan_ip` / `sabnzbd_macvlan_ip` (containers `macvlan_ip`); pin it to an address reserved outside the router's DHCP pool / static assignments to avoid collisions with fixed LAN devices. With macvlan enabled the container also gets `NET_ADMIN` and an operator-owned `.config/qbittorrent/macvlan-default-route.sh` copied to `/custom-cont-init.d/10-macvlan-default-route.sh` (the operator fills the address and gateway) to point the default route at the macvlan gateway, so all egress leaves with the LAN address (the container's `dns` is set to that gateway); a router rule can then keep that address entirely off a transparent proxy. Docker's declarative `gw_priority` network option expresses the same default-gateway choice, but it needs Engine ≥ 28 and a Compose that understands it, so the hook covers older engines. Its WebUI login is a user-overridable vault credential (`vault_qbittorrent_admin_password`, hashed by `roles/helpers/tasks/hash_qbittorrent_password.yml` and rendered as `[WebUI] Password_PBKDF2`); because a single-file bind mount breaks qBittorrent's atomic `qBittorrent_new.conf` → `qBittorrent.conf` rename, the rendered config is seeded INTO the `qbittorrent_config` named volume (while the container is stopped, tracked by a checksum marker) rather than bind-mounted, and `[Meta] MigrationVersion` (`qbittorrent_migration_version`) is pinned so the config migration is not re-run and the rendered `[WebUI]` credentials are read as-is. The seed replaces only the managed `[Legal]`/`[Meta]`/`[WebUI]` sections and keeps every app-managed preference (BitTorrent, RSS, categories, paths) in the volume. Wired into `playbooks/site.yml` as **Phase 7**.


**Whisparr ecosystem notes**: Recyclarr only supports `sonarr`/`radarr` service types — a `whisparr:` config section is **invalid** (fails the whole config); Whisparr quality sync would require Configarr (experimental, and quality-definition sync unavailable). Cleanuparr **does** support Whisparr v2/v3 (add it in the Cleanuparr UI at `http://whisparr:6969`). Bazarr does **not** support Whisparr and no fork adds it, so Whisparr subtitles are handled by **SubGen** (see above), not Bazarr.


**Bindery per-tool instances** (one bindery per external tool, strict one-to-one): because Bindery's `import.drop_folder` is a **single global path** that can only feed one tool, bindery is deployed as a dedicated instance per consumer — `bindery-cwa` (`bindery_cwa_enable`, `bindery_cwa_tasks.yml`, external drop into `cwa.ingest_path` so Calibre-Web-Automated ingests the file), `bindery-abs` (`bindery_abs_enable`, import into the Audiobookshelf library). Storyteller has no Bindery integration and is deployed on its own (see below). Each has its **own independent `apps` entry** (`bindery_cwa`/`bindery_abs`, independent of the target tool's switch), its own named config volume (`bindery_cwa_data`/`bindery_abs_data`), its own media-library subdir (`media/books`/`media/audiobooks`) and a downloads root (`downloads/complete`, the download client's completed folder — SABnzbd appends the per-category subfolder), all created by the playbook. Each instance provisions/keeps a local administrator from `bindery_<instance>_admin_username` (default `admin`) and `vault_bindery_<instance>_admin_password` (empty = generated once): the first account through `POST /api/v1/auth/setup` on an empty instance, or `POST /api/v1/auth/users` when accounts already exist. `BINDERY_LOCAL_AUTH_ENABLED=true` keeps local login available alongside OIDC, and `BINDERY_OIDC_DEFAULT_ROLE=user` makes auto-provisioned SSO users ordinary users. Each stack mounts `/config` (volume) and the shared data root once as `/data`, with `BINDERY_DOWNLOAD_DIR=/data/downloads/<downloads subdir>` and `BINDERY_LIBRARY_DIR=/data/media/<library subdir>` (the external tool's media library, for scan-reconciliation every 6h/manual scan matching dropped files back to Wanted books → Imported); the single mount keeps a drop → library link/move inside one mount point, and `cwa.ingest_path` points at `/data/downloads/cwa-ingest`, the same host dir CWA mounts as `/cwa-book-ingest` for finished ebooks. **`import.mode=external`, `import.drop_folder`, `import.drop_layout`/`drop_link_mode`, `import.drop_pair_gating` and `cwa.ingest_path` are SQLite/web-UI settings, NOT compose env vars** — the compose stack only provides `/config`, `/data` and the `BINDERY_*` env; the user configures the mode after first boot (Settings → General → File Naming; CWA ingest path in Settings → Integrations → Calibre → CWA; pair-gating has no UI: `PUT /api/v1/setting/import.drop_pair_gating` `{"value":"true"}`). For bindery-cwa the handoff is `import.mode=external` + `import.drop_folder=/data/downloads/cwa-ingest` (with `cwa.ingest_path` on the same path), so a finished ebook lands in CWA's ingest folder instead of being written straight into the Calibre library.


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

- `calibre_web_automated` keeps its Calibre library on the host at `media/books` (bind → `/calibre-library`), with `PUID`/`PGID` pinned to the data identity so new books stay `data_puid`-owned. It is user data and therefore **not** in `backup_named_volumes`. Its administrator login is `calibre_web_automated_admin_username` (`apps.hms.calibre_web_automated.users.admin.username`, default `admin`) with `vault_calibre_web_automated_admin_password`; a still-default built-in `admin123` hash is replaced on deploy and an already-changed password is left untouched.
- `komga` is claimed by the deploy through `POST /api/v1/claim` with `app_admin_email` and `vault_komga_admin_password` while the server is unclaimed. `audiobookshelf` runs as `user: data_puid:data_pgid`; an init container chowns the `/config` and `/metadata` volumes on every deploy, and `media/audiobooks` + `media/podcasts` are created by its task. Its first administrator is created at deploy through `POST /init` from `audiobookshelf_admin_username` (`apps.hms.audiobookshelf.users.admin.username`, default `admin`) and `vault_audiobookshelf_admin_password` while `/status` reports `isInit: false`. Its client bundle is built with the `/audiobookshelf` base path, so the root-URL deployment pairs `ROUTER_BASE_PATH=/` with the `strip-audiobookshelf@file` Traefik middleware; without the strip the browser requests `/audiobookshelf/_nuxt/...` and the login page never leaves the Nuxt loading spinner.
- `bindery-cwa` reconciles against the real CWA library (`media/books`) and hands finished ebooks to CWA's watcher through a dedicated ingest folder: host `downloads/cwa-ingest` is mounted at `/cwa-book-ingest` (`CWA_INGEST_DIR`) in `calibre_web_automated`, and Bindery writes to the same directory as `/data/downloads/cwa-ingest`. Keep the two paths distinct per container — `bindery-cwa` addresses it through `/data`, CWA through `/cwa-book-ingest`.
- `bindery-abs` reconciles against `media/audiobooks`, which is AudiobookShelf's `/audiobooks`; the integration talks to `http://audiobookshelf` (port 80) with an ABS API key.
- `epg` runs the iptv-org EPG generator (`ghcr.io/iptv-org/epg`, pinned by digest) to build an XMLTV guide at `https://epg.<domain>/guide.xml` (internal `http://epg:3000/guide.xml`); it keeps the guide in the `epg_public` volume and is the EPG source for Dispatcharr. It is optional and not backed up (regenerable). Two grab modes, chosen by the optional per-channel list at `inventory/host_vars/<host>/.config/epg/channels.yml`: when it does not exist the grab follows `apps.hms.epg.sites` (comma-separated names from iptv-org's `SITES.md`, optionally narrowed by `epg_lang`); a present list renders `channels.xml` into the stack directory, mounts it read-only at `/epg/public/channels.xml`, and drops `SITES` so only the listed `{xmltv_id, site, lang}` entries are grabbed. `epg_cron` sets the refresh schedule and `epg_days` the guide window (`epg_max_connections` bounds concurrent requests). The grab holds every collected programme in memory until it writes the guide, so its peak scales with `channels × days`: `apps.hms.epg.heap_size` (default `4g`) is the Node heap ceiling (`--max-old-space-size`) and `mem_limit` caps the container, which keeps a large grab inside its cgroup instead of driving the host into a global OOM. Channel ids are iptv-org `tvg-id`s, which the imported M3U carries, so Dispatcharr maps each channel to the guide by exact id.
- `kapowarr` manages a comic library at `media/comics` (mounted as `/comics`) with its state in the `kapowarr_db` volume (`/app/db`) and downloads staged in `downloads/kapowarr` (`/app/temp_downloads`); it is routed at `https://kapowarr.<domain>` and reads comics through its own volume/key search, not Prowlarr.
- `komga` (comic/manga server) serves the same `media/comics` library at `/data` (`https://komga.<domain>`, LAN/VPN only) with its state in the `komga_config` bind-backed named volume at `{{ data_path }}/komga/config`, owned by `data_puid`/`data_pgid` so the container runs unprivileged.
- `bazarr` gets `auth.type: form` plus `bazarr_admin_username` (`apps.hms.bazarr.users.admin.username`, default `admin`) and the MD5 hash of `vault_bazarr_admin_password` written into its `config.yaml` while the container is stopped, so the UI requires login and logout works. `autobrr` watches indexer IRC announce channels (and Torznab/RSS feeds) and pushes matching releases into qBittorrent/SABnzbd or the arr apps by container name over `hms_net`; state lives in the `autobrr_config` volume, and it is routed at `https://autobrr.<domain>`. Its first administrator is created at deploy through `POST /api/auth/onboard` from `autobrr_admin_username` (`apps.hms.autobrr.users.admin.username`, default `admin`) and `vault_autobrr_admin_password` while no user exists. `cleanuparr` receives its first administrator through `POST /api/auth/setup/account` and completes setup through `POST /api/auth/setup/complete` from `cleanuparr_admin_username` (`apps.hms.cleanuparr.users.admin.username`, default `admin`) and `vault_cleanuparr_admin_password` while setup is incomplete.
- `storyteller` runs standalone: it keeps its state (library DB, uploads) in the `storyteller_data` volume and mounts `media/storyteller` at `/media/storyteller` and `downloads/storyteller` at `/downloads/storyteller` for books uploaded from the UI or copied onto the host, so there is no Bindery instance driving it. The image's file-writing worker runs as uid `storyteller_uid` (1000), so both host folders are owned by that uid with the data group (`data_pgid`) and mode `2770`: the worker can read/write them and the shared data identity keeps group access, with new files inheriting the data group.

## Dispatcharr: URL import, profiles and channel state

The deploy provisions Dispatcharr's sources through its API; the UI path
(**M3U & EPG Manager**, with *M3U Accounts* and *EPGs* panels) remains for
inspection and manual overrides. The imported iptv-org playlist is a **plain
`.m3u` file URL**, not an Xtream Codes server (`Account Type: STD`); choosing
`XC` makes Dispatcharr call `<url>/player_api.php`, which a static playlist
answers with 404.

**Providers.** `.config/dispatcharr/config.yml` declares each upstream M3U
provider as a remote `url`, the `profile` that receives its auto-synced
channels, and an optional `auto_sync` flag. The deploy fetches the URL, rewrites
its groups (see **Channel groups**), writes the result into the panel volume and
creates one STD M3U account per provider (named after it, marked
`managed_by: docker-stack-iac`) that reads that local copy. It assigns the
account's groups to the provider's base profile with
`channel_numbering_mode: provider`, enables auto channel sync and refreshes the
account only when the playlist checksum changed. An account created by hand is
outside the managed set and is left untouched; an account whose provider
disappears from `config.yml` is removed together with its base profile.

**Channel groups and order.** iptv-org joins a channel's categories with `;`
(`group-title="Animation;Kids;Religious"`), which Dispatcharr would otherwise
keep as one group name. `channel_groups.single_category` (default true) makes the
import use one category per channel: `scripts/rewrite_m3u_groups.py` splits a
multi-value group and keeps the first category, or the first entry of
`channel_groups.prefer` that the channel carries. A single-value group (a
country, a hand-curated list) is left untouched, so a country-grouped playlist
keeps its dimension. A compound group left empty by an earlier upstream import
disappears when Dispatcharr prunes stale groups (`stale_stream_days` retention);
`single_category: false` keeps the source groups.

The rewrite assigns each `tvg-id` a stable `tvg-chno` from the persistent map
`/data/import/config/channel-numbers.json`. Existing channels keep their number
across refreshes, a new `tvg-id` takes the next unused number, and a removed
`tvg-id` keeps its entry so a re-add restores the old number. Dispatcharr's
Provider numbering uses `tvg-chno` as-is, so numeric channel ids
(`epg_channel_id`) stay fixed; clients sort the list by the `CC>` prefix in the
channel name. The panel's auto-sync groups keep Provider numbering and park
their unused fallback number above the range, so the group editor shows no
range warning: the fallback never collides with a real channel, and the source
number is always present.

**Channel profiles.** A profile is a filtered view over the same channels
(numbers and guide shared, no duplicate streams); loading a profile as its own
M3U account would import nothing because Dispatcharr keys a stream by its URL.
Next to each provider's base profile, `channel_profiles` defines extra profiles
from iptv-org's category/country/language playlists. Each dimension is a union,
and the declared dimensions are intersected; `exclude_categories` and
`exclude_names` subtract afterwards. `scripts/build_profile_channels.py` applies
the map on every deploy and only rewrites a profile whose membership changed:

```yaml
channel_profiles:
  iptv-org.kids:
    categories: [animation, education, family, kids]
    countries: [US, CA, UK, AU, NZ, IE, SG]
    exclude_names: ["south ?park"]
```

That is `(Animation ∪ Education ∪ Family ∪ Kids) ∩ (US ∪ CA ∪ UK ∪ AU ∪ NZ ∪ IE ∪ SG)`
minus any channel whose effective name matches the regex. `exclude_categories`
is available as an extra subtractor, but with explicit categories it is
normally redundant. The data comes from iptv-org's generated dimension playlists
(`https://iptv-org.github.io/iptv`), which are built from its public channel
catalog; the ids are the same `tvg_id`s the imported M3U carries. Slugs are
lowercased for the URL.

An empty intersection fails the run instead of emptying the profile, and an
invalid regex fails with the offending value. A custom profile may not reuse a
provider's base profile name.

**Channel names.** `channel_names.format` (default `"{cc}>{name}"`) prefixes
each name with the channel's country code and strips an existing prefix plus
`(1080p)`/`(720p)`/`[Geo-blocked]`/`[Not 24/7]` suffixes;
`channel_names.overrides` maps a `tvg_id` to a verbatim name. The code comes
from a country named in the channel title first (`Pluto TV Cult Films (Germany)`
with `.de@GB` → DE), then from the `tvg_id` feed
(`ThePetCollective.us@Australia` → AU), then from the `tvg_id` country suffix
(`TCM.us@East` → US), then an existing `[CC]` prefix. A title that names more
than one country (`AXN Black (United States) Hungary`) is ambiguous and falls
through to the feed. A single title country therefore wins over a contradicting
feed; use an override when a title names a country as content rather than as its
origin. Country names are also recognised in the spellings and spacing iptv-org
uses (`Czechia`, `Turkiye`, `Magyar`, `CzechRepublic`) and with a leading or
trailing quality tag (`ArgentinaHD`). A two-letter token counts only when it
really is a country code, so a region or language token (`ABCTV.au@SA`,
`CuriosityNOW.de@EN`) and a title code the feed does not repeat (`Funny AF`) fall
through. `scripts/apply_channel_names.py` writes the name through the
panel's native channel override for auto-created channels (`ChannelOverride`), so
it survives the next M3U sync, and patches the row name for the rest. Each run
recomputes the name from the row's freshly synced name, so an upstream rename or
feed change reaches the override on the next sync; until then the override keeps
the name stable. Only a channel whose effective name differs is written, so a
converged host reports no change.

**Stream profiles.** The panel's built-in `Streamlink` profile pulls HLS/DASH
at its best rendition and is the global default (Settings → Stream Settings →
Default Stream Profile); `FFmpeg` handles raw MPEG-TS/FLV endpoints. A
provider's optional `include` keeps only entries whose display name matches a
regex, so a second provider can import a small subset of a larger playlist.
Its optional `stream_profile` pins every channel from that provider to one
stream profile; `FFmpeg (loop, guarded)` replays a finite VOD playlist and is
not a substitute for a live source. Its optional `backup_streams` is a URL or
list of URLs. The adapter accepts the
iptv-org API `streams.json` and M3U playlists; an M3U entry is matched by exact
`tvg-id` or by its normalized display name (for example `CCTV-13` to
`CCTV13.cn`). Several providers may share one `profile`; each still creates its
own channels, so overlapping playlists would duplicate channels. The index
playlist carries exactly one URL per feed, and Dispatcharr creates one channel
per playlist entry, so appending the alternates to the M3U would create
duplicate channels.
`scripts/attach_backup_streams.py` instead creates a managed custom stream for each
extra URL and patches the matching channel's stream list: primary first,
alternates next, slate last. Managed backups carry a `[backup]` suffix so the
script can prune a URL that disappears from the sources. An M3U source is
attached as-is, preserving its entry order. A dead primary then fails over to
a live alternate instead of reaching the slate.

Because Dispatcharr applies one stream profile to the whole channel chain, the
assignment script picks the profile from every stream, not the first URL:
`yt-dlp (guarded)` for a YouTube-only channel, `FFmpeg (headers, guarded)` when
a non-HLS stream exists and any stream has a `Referer`/`User-Agent`,
`FFmpeg (guarded)` for the remaining non-HLS chains, `Streamlink (headers,
guarded)` when every stream is HLS/DASH and any has headers, and
`Streamlink (guarded)` otherwise. The header map written by
`scripts/assign_stream_profiles.py` covers the primary and every backup entry.
A YouTube URL is ignored for the chain choice when another stream exists,
because yt-dlp cannot play the HLS/TS alternate. The script also sets the
panel's `is_radio` flag for channels marked radio or named "radio", so players
use their audio pipeline. Only a channel whose profile or radio flag differs is
patched.

A mapping flagged `proxy: true` (or `sni: false`) in `referers.yml` stays
behind `nginx-iptv`, which owns the SNI-off / certificate rules the panel cannot
express; every other mapping is fetched directly with its headers.

**Referer proxy.** Streams that reject a request without a `Referer` are served
through the `nginx-iptv` container on `hms_net`, or fetched directly by the
`Streamlink (headers)` profile from the same map. The operator owns the
host→Referer map at
`inventory/host_vars/<host>/.config/nginx-iptv/referers.yml`; the import rewrites
every matching source-M3U URL to `http://nginx-iptv/<id>/<rest>` when it builds
the header map, so Dispatcharr uses the proxy without separate header
configuration. Relative HLS segments stay behind the proxy; absolute URLs in the
manifest are rewritten. The container is not published on the LAN: nginx-iptv,
not the player, resolves the compose-network name. A mapping can set `sni: false`
for an edge that drops the handshake on its own name but serves the property from
the default certificate, and `redirects` to rewrite a `Location` header from
another mapping (an upstream short link that answers with a proxied host). It
adds only a Referer; token/signature refresh, DRM, login/session, anti-bot and
non-HTTP protocols are out of scope.

**Honk routing.** `.config/dispatcharr/honk/` holds the operator-maintained
lists the routing generator reads: `iptv-routing-exclude.txt` (delegated to
`99-custom-routing.dae` or the default fallback), `iptv-direct-hosts.txt`
(pinned `direct`, for GSLB targets that only appear at playback time), `iptv-shared-hosts.txt` (pinned
to the shared `IPTV` group for brands whose real CDN host appears after a
redirect, e.g. `jmp2.uk` → `ipv4.pluto.tv` → `*.plutotv.net`) and
`iptv-group-hosts.txt` (`<host|*.suffix> <GROUP>` overrides). The scripts in
`.config/dispatcharr/tools/` are operator tools; the deploy does not run them.
`build_iptv_routing.py` reads the provider M3U (`--m3u`, the current input) or a
metadata snapshot (`--metadata`) and writes the dae fragments
(`20/21/22-iptv-major-routing.dae` plus `40-iptv-minor-routing.dae`);
`report_iptv_routing_gaps.py` cross-checks a snapshot's hosts against the routes
(a host used by one country but routed to the shared group, another country, or
not routed reaches the wrong egress).

One rule decides every stream host. A host used by channels of **one** country
takes that country's group, or its `IPTV-<CC>` sibling when the generator runs
with `--iptv-siblings`; the sibling has the same node filter and
`final: IPTV`, so a country with no healthy node falls back to the manually
selected IPTV group. Its qname still resolves through the plain
`googledns_<cc>` upstream, because both groups select from the same country
nodes. Regenerate with `--iptv-siblings` when the router declares the siblings;
without it the generator targets the plain groups and the next run reverts the
sibling routing. Every target group must be declared in `subscription.dae`: honk rejects a
configuration that routes to an unknown group. `CN` has no proxy group, so its
channels resolve through `alidns` and route `direct` — and a host that **any**
CN channel uses stays `direct` even when other countries share it. A country the
router declares no group for takes the shared group (there is no HK fallback for
an unnamed country). A host used by channels of **more than one** country takes
one shared group (`--shared-group`, default `IPTV`): the router only sees the
destination host, not the URL path, so such a host cannot be split per channel.
That group is a `policy: select` group
in the router's `subscription.dae`; pick a node there and both the stream and its
DoH query leave through it. Guide sites are routed by `iptv-guide-hosts.txt`
(`<host> <GROUP>`), not by the shared group, so the unattended grab does not
depend on a manual node selection.

**XC clients.** A declared `xc_users` entry becomes a Standard panel user; a
player authenticates with that username and its `xc_password` (not the UI
password), which is kept in `vault_dispatcharr_xc_password`. The deploy generates
a password only when neither the vault nor the panel account has one: an account
that already carries an `xc_password` is adopted into the vault, so a rewritten
vault never invalidates players that are already configured. Only changing the
value in the vault rotates the credential; the deploy then reports the affected
users, and every player must be updated. An omitted `profiles` list means every
profile, including an optional adult profile; list the intended profiles
explicitly. Dispatcharr throttles failed credential
attempts per client IP (10 per minute on the pinned image) into a one-minute
lockout and a single HIGH inbox notice; the offending IP is listed under
**Stats → System Events** (`login_failed`, reason `XC auth rate limited`).

**Output ids.** The M3U/EPG output uses the upstream default
(`channel_number`), which matches the XC player API's `epg_channel_id` (also the
channel number). `?tvg_id_source=tvg_id` emits the channel's tvg-id for clients
that pair the M3U `tvg-id` with the XMLTV channel id; `gracenote` emits the
TMS/Gracenote station id. There is no panel-wide setting, and the value only
affects the output ids, never playback.

Channel numbers are persisted per `tvg-id`, so **numeric** output ids stay
fixed across refreshes and a cached guide keeps matching the same channel; new
channels append at the next unused number. An M3U + XMLTV client (Jellyfin,
TVHeadend, ...) that pairs the M3U `tvg-id` with the XMLTV channel id can still
give `?tvg_id_source=tvg_id` on **both** its playlist and its guide URL to use
the stable `tvg_id`s (`ACTV.be@SD`). iptv-org/epg emits tvg-ids; Gracenote is
not used.

**Client playlist refreshes.** Dispatcharr renders every channel name, guide
`<display-name>` and HDHR `GuideName` from the channel row, so a renamed channel
reaches every client surface as soon as the row changes. A player that caches
its channel list keeps the old labels until it refetches: an Xtream source
refetches through `player_api.php`, an M3U source needs a manual playlist
reload, and a guide-only refresh does not rename channels. A player that never
requests `player_api.php`/`/output/m3u` after a rename (`docker logs dispatcharr`
shows only `/live/...` playback) is replaying its local copy; remove and re-add
the source in the app, or force its playlist reload.

**Guide.** When `apps.hms.epg.enable` is on, the deploy creates the `epg` XMLTV
source pointing at `http://epg:3000/guide.xml` (same `hms_net`) before the
channel matching. The guide's channel ids are the iptv-org `tvg_id`s, which the
imported M3U carries, so the deploy maps each channel to the guide entry with the
same `tvg_id`; a channel the guide does not cover keeps no EPG assignment, so
Dispatcharr's built-in dummy programmes apply. Dispatcharr only parses programme
data for guide entries mapped to a channel. The deploy also repairs a wrong
binding: a channel whose guide entry carries another channel's `tvg_id` is
moved to the right entry when the guide declares one, and cleared when it does
not.

The grab list is generated from the running panel by the 09:30
`dispatcharr-refresh.timer`: it reads each channel's effective `tvg_id`, maps it
to the first entry in `https://iptv-org.github.io/api/guides.json` whose site the
running image ships, and writes `channels.xml`. The `epg` container's daily grab
(`apps.hms.epg.cron`, default 10:00) reads it; a changed list is picked up by
that grab rather than a container restart. `inventory/host_vars/<host>/.config/epg/channels.yml`
is a bootstrap: the deploy renders it to `channels.xml` only when the file does
not exist yet. Without either, `apps.hms.epg.sites` (comma-separated names from
`SITES.md`, optionally narrowed by `epg_lang`) is passed as `SITES`. The static
list's sites are validated against the running image, so a site it cannot load
fails the deploy with the unsupported names.
After the deploy, a missing or stale guide with no grab running, or a guide
carrying fewer than three quarters of the declared channels, fails the deploy
with the guide path and the channel count.

The plugin's name-based writes (`auto_match`, `heal_apply`) are not scheduled by
the project; run them manually from the panel when a channel's `tvg_id` does not
match the guide. The deploy sets the plugin's Channel Profile scope to the base
profile `iptv-org`. With `ignore_geographic_tags: true` those writes strip the
`[CC]` tag and can bind the first same-named channel from another country; the
committed setting is `false` so a name match stays country-aware.

**Periodic refresh.** `apps.hms.dispatcharr.refresh_on_calendar` (a systemd
`OnCalendar` expression, empty by default; the reference host sets
`*-*-* 09:30:00`) installs `dispatcharr-refresh.timer`. The service runs
`scripts/dispatcharr_refresh_apply.py` inside the panel: it fetches every
provider URL, rewrites the group/name policy, refreshes the M3U account when
the local copy's checksum changed, attaches the provider's `backup_streams`
entries to their channels, then runs `assign_stream_profiles.py`,
`build_profile_channels.py` and `apply_channel_names.py`. It then runs
`scripts/sync_epg_channels.py` on the host, which regenerates the epg channel
list from the panel and `guides.json`; the epg container's 10:00 grab consumes
it. A panel-initiated M3U refresh bypasses those scripts; the timer is what keeps
new and removed channels (and their guide list) fully converged without a
control-node deploy. iptv-org publishes once a day at 00:00 UTC (08:00 CST), so
one run after it is enough; the timer does not restart `epg` unless the list
changed, and the epg grab itself stays on its own daily schedule.

**Channel state.** Channel rows, exact channel numbers and per-profile
overrides are UI-owned state in the `dispatcharr_data` volume, which the backup
scheme archives. The deploy converges the accounts, base profiles, custom
profile membership, group names, stream profiles and channel names from
`config.yml`; a stack rebuilt without its volume re-imports the M3U and
re-applies them. A channel added in the UI is not persisted in `config.yml`, so
a rebuild without the volume loses it.


## Dispatcharr plugins: provisioning and the recommended set

`apps.hms.dispatcharr.install_plugins` is the single source of truth for the
plugin set. The deploy reads the plugins actually installed in Dispatcharr,
installs (or downgrades) every declared plugin to the exact release pinned in
`roles/hms/vars/main.yml` (`dispatcharr_plugin_versions`), SHA256-verifies it,
reloads the registry and applies the optional `enabled` switch, then uninstalls
every installed plugin that is not in `install_plugins`. The reconciliation is
idempotent: an absent plugin is installed, an unexpected one is removed, and a
plugin already at its pin is left alone. Uninstalling a plugin only removes its
code; its operator settings in `config.yml` are never rewritten.

The optional `host_vars/<hostname>/.config/dispatcharr/config.yml` supplies the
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
| `epg_janitor` | guide-source freshness watchdog and missing-guide scan; name-based matching is a manual panel action, while the deploy's exact `tvg_id` pass covers the imported channels |
| `could_not_dispatch` | shows a slate instead of a black screen when every stream of a channel is dead; the deploy hands it the service-account API key, so a channel returns to its stream once one answers |

`epg_janitor` runs these read-only/freshness actions on the cron schedules from
`config.yml` (`schedules` is deploy glue, not a plugin field):

| Knob | Default | Action |
|---|---|---|
| `schedules.scan_missing` | `0 7 * * *` | read-only `scan_missing_epg` over a 12-hour window |
| `schedules.remove_bad_epg` | `""` | destructive: clears the EPG binding of every channel the last scan found empty |
| `schedules.heal_dry_run` | `""` | read-only heal preview |

The **freshness watchdog is plugin-managed**, not a deploy cron: the settings
`watchdog_enable` and `watchdog_check_interval_hours` describe it, and the
plugin arms its own `epg_janitor_watchdog_check` Beat row when the settings are
validated. After merging the settings the deploy therefore invokes the plugin's
`validate_settings` action, which is also what applies the scope and arms the
watchdog.

The name-based write actions (`auto_match`, `heal_apply`) are **not scheduled**
by the project. Run them manually from the panel for a channel whose M3U
`tvg_id` does not match the guide. The plugin stores one Channel Profile
scope (`settings.channel_profile_name`); the deploy sets it to the base profile
`iptv-org`, so a manual run considers every channel. Empty would match every
channel too; a non-existent profile, or one with no visible channels, makes the
plugin fail before matching. Both write actions share that one scope; the plugin
stores a single settings object, so per-action scopes are not supported.

The scope limits which channels the matcher may change, not which guide source
it reads (`epg_sources_to_match`). It does not make the match safe for a remote
provider whose guide names lack the `[CC]` tag: `ignore_geographic_tags: false`
keeps the tag in both names, so `[TH] Channel 8` only matches `[TH] Channel 8`
instead of `[RU]`/`[SG]`, but the matching is still name-based. Within one
country, similar names (HD/SD or sibling feeds) can still be overwritten, and
`allow_epg_without_programs` changes the candidate set; the exact `tvg_id` pass
remains the only identity-level guarantee.

The deploy's exact matcher reads the optional `.config/epg/channels.yml`, assigns the guide
entry whose `tvg_id` equals the channel's `tvg_id`, corrects an assignment that
points at another channel's entry, and clears one whose channel has no guide
entry. A guide entry without programmes is still mapped; Dispatcharr shows no
programmes until the source fills.

Redundant for this deployment: `lineuparr` (needs a provider lineup),
`channel_maparr`/`automap_channelarr` (overlap with Dispatcharr's built-in Auto
Channel Sync), `underfed` (overlaps the proxy failover), `channel_name_cleaner`
(names are cleaned by `scripts/apply_channel_names.py`), `stream_mapparr`
(stream selection is part of the import's stream profiles), `epg_and_sports_editor` (overlaps the EPG
matching and cleanup).

`could_not_dispatch`'s in-use list is drawn on the optional second card
(`media_source_full` in the plugin settings), so `show_in_use` has no effect
while the deploy renders a single card.

### Proxy health timings

Dispatcharr's proxy decides when a stream is dead and the channel fails over to
the next stream in its chain, ending on the `could_not_dispatch` slate. The
deploy renders that slate as a pure-black 1920x1080 card with a white caption;
`plugins.could_not_dispatch.slate` sets `text`, `font_size`, `background` and
`foreground` (`0xRRGGBB`); it re-renders only when the render signature changes
and restarts the plugin fallback so the new image is served. The deploy
provisions these timings into the `proxy_settings` group (other keys in that
group stay operator-owned and are preserved):

| Knob (`apps.hms.dispatcharr.*`) | Default | What it governs |
|---|---|---|
| `stream_startup_timeout` | `40` | seconds without data on a new connection before the next stream is tried |
| `max_retries` | `1` | attempts per stream URL before the chain advances |
| `connection_timeout` | `20` | seconds without data on a running stream before it counts as unhealthy |
| `buffering_timeout` | `20` | seconds of stalled playback before failover |

### Guarded stream profiles

Every channel is assigned a guarded profile by `scripts/assign_stream_profiles.py`
on deploy and in the daily refresh: `Streamlink (guarded)`,
`Streamlink (headers, guarded)`, `Streamlink (insecure, guarded)`,
`Streamlink (headers, insecure, guarded)`, `FFmpeg (guarded)`,
`FFmpeg (headers, guarded)`, `FFmpeg (loop, guarded)` and `yt-dlp (guarded)`.
`scripts/stream_guard.py` starts the matching command,
forwards its MPEG-TS unchanged, and exits non-zero when the relayed transport
stream has not carried any audio or video elementary stream within
`stream_guard.grace` seconds (default 8). A payload whose first bytes are
`ARCVIDEO-PROTECTED` is rejected immediately instead of being relayed as
undecodable data. A source that is genuinely video-only or audio-only is
relayed unchanged. Dispatcharr then advances the chain, so a source that
accepts the connection but never produces decodable media reaches the slate
instead of buffering indefinitely. Each channel uses one upstream connection:
the guard inspects the output of the real command rather than probing the URL
separately.

The slate URL is relayed as-is by the guard. Dispatcharr applies the channel
profile to the fallback stream too, so the slate has to play under every
profile; a raw `.ts` is not a URL Streamlink accepts, and the relay is what
makes the fallback work for Streamlink channels. `max_retries: 1` keeps a
failed first attempt from spending the startup budget three times, so a dead
source reaches the slate in about 15 seconds.

The trade-off is the other direction: a genuinely dead channel now walks its
whole stream chain before the slate appears, so the wait before the card grows
with `stream_startup_timeout` times the number of streams in the chain. Lower
the knobs for providers that answer fast; keep them above the slowest source of
the lineup. The current values are only written when they differ from the panel,
so a UI edit is corrected on the next deploy — override the knob in
`apps.yml` instead of editing the panel.

The host health is DNS-only: a host that answers DNS but returns an empty or
TLS-broken stream stays in the chain until the failover timings expire. Replace
the channel's source in the upstream playlist (or through the panel) when a host
is unusable.
