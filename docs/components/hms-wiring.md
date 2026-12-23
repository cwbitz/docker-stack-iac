# hms wiring cookbook

How the hms containers are connected to each other, pair by pair: who calls whom,
which credential it needs, what to type, and how to verify it. Settings live in each
app's own database; this file is the operator-facing recipe for them.

Three layers, and each layer only talks to the next one:

```
                     ┌──────────── indexer layer ────────────┐
   indexers (NZBGeek, trackers) ──► Prowlarr ──► Sonarr / Sonarr-4K / Radarr /
                                                 Radarr-4K / Lidarr / Whisparr
                                                       │
                     ┌──────────── download layer ───────┴───┐
                       SABnzbd / qBittorrent ◄───────────────┘
                       (also fed by Bindery)
                                                       │
                     ┌──────────── library layer ────────┴───┐
   CWA ◄── ingest folder ◄── Bindery ──► AudiobookShelf
   Jellyfin / Navidrome / Storyteller read the media tree directly
```

Rule of thumb: **container-to-container calls use the service name and the internal
port** (`http://sonarr:8989`), never the public hostname. Only URLs typed into a
browser (Feishin, bookmarks) use `https://<subdomain>.<domain>`.

## Credentials map

| Credential | Lives in | Needed by |
|---|---|---|
| `vault_sonarr_api_key` / `vault_sonarr_4k_api_key` | `vault.yml`, injected as `SONARR__AUTH__APIKEY` | Prowlarr, Seerr, Bazarr, Cleanuparr, Recyclarr |
| `vault_radarr_api_key` / `vault_radarr_4k_api_key` | same | same |
| Lidarr / Whisparr API key | generated into `vault_lidarr_api_key` / `vault_whisparr_api_key` and injected as `LIDARR__AUTH__APIKEY` / `WHISPARR__AUTH__APIKEY` (UI fields read-only) | Prowlarr, Seerr, Bazarr, Cleanuparr |
| Prowlarr API key | generated into `vault_prowlarr_api_key` and injected as `PROWLARR__AUTH__APIKEY` | Bindery |
| SABnzbd **API Key** | app-generated in `/config/sabnzbd.ini` by the deploy and adopted into `vault_sabnzbd_api_key` (`Config → General → Security → API Key` is read-only) | Sonarr, Radarr, Prowlarr, Cleanuparr, Bindery |
| SABnzbd **NZB Key** | same page | nothing in this stack (add-only integrations) |
| qBittorrent WebUI user/password | `vault_qbittorrent_admin_password` | Prowlarr, Cleanuparr, Bindery |
| Jellyfin admin e-mail + password | created in Jellyfin's first-run wizard | Seerr |
| AudiobookShelf API token | `ABS → Settings → API Keys` | Bindery |
| Indexer account (e.g. NZBGeek geek key) | the indexer's own account page | Prowlarr |

## Path map

Same host directory, different container paths — this is the most common source of
"it cannot find the files".

| Host | Seen by | As |
|---|---|---|
| `<data>/media` | arr family, Bazarr, bindery-* | `/data/media` |
| `<data>/media` | jellyfin | `/media` (ro) |
| `<data>/media/music` | navidrome | `/music` (ro) |
| `<data>/media/nsfw` | subgen | `/media/nsfw` |
| `<data>/media/books` | calibre-web-automated | `/calibre-library` |
| `<data>/media/audiobooks` | audiobookshelf | `/audiobooks` |
| `<data>/media/podcasts` | audiobookshelf | `/podcasts` |
| `<data>/media/storyteller` | storyteller | `/media/storyteller` |
| `<data>/downloads` | arr family, bazarr, bindery-*, calibre-web-automated | `/data/downloads` / `/downloads` |
| `<data>/downloads/cwa-ingest` | calibre-web-automated | `/cwa-book-ingest` |
| `<data>/downloads/storyteller` | storyteller | `/downloads/storyteller` |

## 1. Indexer → Prowlarr

`Prowlarr → Indexers → Add Indexer`, pick the definition, fill `Base URL` and the
site's API key. Usenet/Newznab indexers use the key only; trackers may need
credentials in `Indexer Options`.

Verify: the row shows a green icon and `Test` passes.

## 2. Prowlarr → arr apps

`Prowlarr → Settings → Apps → Add Application`.

| Field | Value |
|---|---|
| Name | `Sonarr` / `Sonarr-4K` / `Radarr` / `Radarr-4K` / `Lidarr` / `Whisparr` |
| Sync Level | `Full Sync` |
| Tags | empty (see §3 — a tag here filters which indexers sync) |
| Prowlarr Server | `http://prowlarr:9696` |
| <App> Server | `http://sonarr:8989`, `http://sonarr-4k:8989`, `http://radarr:7878`, `http://radarr-4k:7878`, `http://lidarr:8686`, `http://whisparr:6969` |
| API Key | that app's own key (the Prowlarr form asks for the **target** app's key) |

Then press `Sync App Indexers`. Verify: `Settings → Apps` shows a green check and the
app's `Settings → Indexers` lists `… (Prowlarr)`.

## 3. Prowlarr → FlareSolverr

`Prowlarr → Settings → Indexers → Indexer Proxies → + → FlareSolverr`.

| Field | Value |
|---|---|
| Name | `FlareSolverr` |
| Tags | leave **empty** to apply to every indexer, or a tag such as `flaresolverr` |
| Host | `http://flaresolverr:8191/` |

Tag semantics — they cut both ways:

- proxy with **no** tags applies to **all** indexers;
- proxy **with** tags applies only to indexers carrying one of them;
- an indexer that carries a tag only syncs to apps that carry the same tag.

So "only these indexers use FlareSolverr" needs the same tag on the proxy, on those
indexers **and** on the apps that should receive them. Usenet indexers never need it.

## 4. Prowlarr → download clients (optional)

Only used when you click a release in Prowlarr's own search page. Automated grabs go
app → download client directly (§5), so an empty list is fine.

`Settings → Download Clients → +` → SABnzbd / qBittorrent, same values as §5.

## 5. arr → download clients

`Sonarr/Radarr/Lidarr/Whisparr → Settings → Download Clients → +`.

| Field | SABnzbd | qBittorrent |
|---|---|---|
| Host | `sabnzbd` | `qbittorrent` (or its macvlan address when `use_macvlan`) |
| Port | `8080` | `8080` |
| Use SSL | off | off |
| API Key | SABnzbd API key (not the NZB key) | — |
| Username / Password | empty (no UI auth) | qBittorrent WebUI credentials |
| Category | see table below | same |

| Instance | Category |
|---|---|
| Radarr | `movies` |
| Radarr-4K | `movies-4k` |
| Sonarr | `tvshows` |
| Sonarr-4K | `tvshows-4k` |
| Lidarr | `music` |
| Whisparr | `nsfw` |
| Bindery-cwa | `books` |
| Bindery-abs | `audiobooks` |

SABnzbd needs the matching category with a folder (`Config → Categories`), otherwise
the job silently falls back to `Default` and lands in the `complete` root:

| Category | Folder/Path |
|---|---|
| `movies` | `movies` |
| `movies-4k` | `movies-4k` |
| `tvshows` | `tvshows` |
| `tvshows-4k` | `tvshows-4k` |
| `music` | `music` |
| `nsfw` | `nsfw` |
| `books` | `books` |
| `audiobooks` | `audiobooks` |

Folders are relative to `/data/downloads/complete`, which is the same host directory
the arrs see, so no remote path mapping is needed.

Verify: `Test` is green; a grab shows up in the client under the right category.

## 6. arr root folders

`Settings → Media Management → Add Root Folder` — the **container** path:

| Instance | Root folder |
|---|---|
| Radarr | `/data/media/movies` |
| Radarr-4K | `/data/media/movies-4k` |
| Sonarr | `/data/media/tvshows` |
| Sonarr-4K | `/data/media/tvshows-4k` |
| Lidarr | `/data/media/music` |
| Whisparr | `/data/media/nsfw` |

No folder per movie/show is needed; the arrs create them on import.

## 7. Bazarr → arrs

`Bazarr → Settings → Radarr` and `→ Sonarr`; add one entry per instance (it supports
several of each).

| Field | Value |
|---|---|
| Address | `radarr`, `radarr-4k`, `sonarr`, `sonarr-4k` |
| Port | `7878` / `7878` / `8989` / `8989` |
| Base URL | `/` |
| API Key | that instance's key |
| SSL | off |
| Path Mappings | **leave empty** — Bazarr mounts the same `/data` tree, so the paths the arrs report are already valid |

Enable `Sync with Radarr/Sonarr on connection establishment`, then press `Test`.
Bazarr writes subtitles next to the media files, so it needs the library to be
writable (it is: `/data` is rw).

Bazarr does not support Whisparr; Whisparr subtitles come from Subgen (§12).

## 8. Seerr → arr apps

`Seerr → Settings → Services` (Sonarr / Radarr), one entry per instance:

| Field | Value |
|---|---|
| Default Server | on for the main instance (movies/tvshows) |
| 4K Server | on for the 4K instances only |
| Server Name | `sonarr`, `sonarr-4k`, `radarr`, `radarr-4k` |
| Hostname or IP | the service name (`sonarr`), no scheme |
| Port | `8989` / `7878` |
| Use SSL | off |
| API Key | that instance's key |
| URL Base | empty |
| Quality Profile / Root Folder / Minimum Availability | pick from the dropdowns (they are read live from the arr) |
| Tags | empty |

The root folder dropdown is empty until the arr has one (§6) — that is the usual
"why is this list empty" cause.

## 9. Seerr → Jellyfin

`Seerr → Settings → Jellyfin`:

| Field | Value |
|---|---|
| Server URL | `http://jellyfin:8096` |
| Admin e-mail / password | the Jellyfin administrator account (not an API key) |

This lets users sign in to Seerr with their Jellyfin account and lets Seerr mark
requests as available. Seerr's environment file carries no Jellyfin credentials, so
this step is UI-only.

## 10. Jellyfin → Dispatcharr (Live TV)

`Jellyfin → Dashboard → Live TV`:

| Panel | Field | Value |
|---|---|---|
| Tuner Devices | Tuner Type | M3U Tuner |
| Tuner Devices | File or URL | `http://dispatcharr:9191/output/m3u/<profile>?tvg_id_source=tvg_id` |
| TV Guide Data Providers | Type | XMLTV |
| TV Guide Data Providers | File or URL | `http://dispatcharr:9191/output/epg/<profile>?tvg_id_source=tvg_id` |

Keep `?tvg_id_source=tvg_id` on **both** URLs. Jellyfin pairs the tuner and the
guide by id; the parameter makes both sides use the stable `tvg_id`
(`ACTV.be@SD`) rather than the numeric channel number. Channel numbers are
persisted per `tvg-id` across refreshes, so the default numeric ids also stay
stable; using `tvg_id` remains the more explicit pairing.

Use the profile names the deploy creates: `iptv-org` for the full base set, or a
custom profile from `.config/dispatcharr/config.yml` such as `iptv-org.kids`.
Add one tuner + one guide per profile you want to watch. Jellyfin merges every
tuner into a single guide, so mounting a profile together with the base (or with
its parent) duplicates the same channels; mount the leaf profiles you need, not
both.

The URLs point at the `hms_net` service name, so leave them unencoded (the profile
name contains dots only). Dispatcharr's `/hdhr` endpoint is the HDHomeRun
alternative; the M3U tuner is what exposes profiles.

Editing the file instead of the UI: **stop Jellyfin first** (`docker stop jellyfin`),
edit `/config/config/livetv.xml`, then start it — Jellyfin rewrites that file from
its in-memory options on shutdown, so an edit made while it runs is lost.

Clients that speak Xtream Codes (most iOS/tvOS/Android IPTV apps) bypass Jellyfin:
point them at `https://<dispatcharr host>` with an `xc_users` account declared in
`.config/dispatcharr/config.yml` (username = Dispatcharr user, password =
`vault_dispatcharr_xc_password[<name>]`). Its profiles limit which channels the
client can list and play; the category list is the channel groups (content type).

## 11. Bindery → Prowlarr and SABnzbd

Each Bindery instance (`bindery-cwa`, `bindery-abs`) is configured on its own.

`Settings → Sources → Indexers → Add Prowlarr`:

| Field | Value |
|---|---|
| URL | `http://prowlarr:9696` |
| API Key | Prowlarr's API key |

`Settings → Sources → Download Clients → Add Client`:

| Field | Value |
|---|---|
| Type | SABnzbd |
| Host / Port | `sabnzbd` / `8080` |
| Use SSL | off |
| URL Base | empty (`/sabnzbd` is only a placeholder) |
| API Key | SABnzbd API key |
| Category | `books` (cwa) / `audiobooks` (abs) |
| Download client path remap | **empty** — Bindery and SABnzbd share `/data` |

## 12. Bindery → CWA (filesystem) and → AudioBookShelf (API)

Two different mechanisms, which is why only one of them needs a credential.

`bindery-cwa → Settings → Integrations → Calibre`:

| Field | Value |
|---|---|
| Library path | `/data/media/books` (Bindery's view of CWA's library; **not** `/data/calibre-library`) |
| Write integration | `Off` — the write path is the ingest folder below |
| Library import | `On` — read the existing library so Bindery does not re-download |
| CWA ingest folder path | `/data/downloads/cwa-ingest` (Bindery's view of CWA's `/cwa-book-ingest`) |

CWA watches `/cwa-book-ingest`, which the playbook bind-mounts from
`<data>/downloads/cwa-ingest`; the two containers address one host directory under
different paths. No API key: the hand-off is a file write.

`bindery-abs → Settings → Integrations → AudioBookShelf`:

| Field | Value |
|---|---|
| Base URL | `http://audiobookshelf` (port 80) |
| API Token | ABS → `Settings → API Keys` |

ABS is driven over HTTP (library lookups, rescan triggers), so it needs a token.
Files themselves land in `/data/media/audiobooks` = ABS `/audiobooks` (podcasts use `/data/media/podcasts`).

## 13. Subgen

No wiring at all: the image has no web UI (`GET /` answers that the UI was removed)
and publishes no port. It watches `TRANSCRIBE_FOLDERS=/media/nsfw` and writes
subtitles next to the files. Anything Whisparr imports into `<data>/media/nsfw` is
picked up automatically; there is nothing to add in Whisparr.

## 14. Navidrome → Feishin

Feishin runs in the browser, so its `Server URL` must be reachable **from the
browser**: `https://navidrome.<domain>`. A container name (`http://navidrome:4533`)
never resolves there, and Navidrome publishes no host port. The compose template
already renders `SERVER_URL` with the public hostname; the UI field only matters for
extra servers.

## 15. Recyclarr

No wiring in the UI. The playbook renders `recyclarr.yml` with each enabled
instance's URL and API key from the vault, and merges the operator fragments of
`inventory/host_vars/<host>/.config/recyclarr/` (TRaSH guide profile per
instance, naming, media management) over it. The server applies the rendered config on its built-in daily schedule
(`settings.yml` → `server.schedule.cron`); `docker exec recyclarr recyclarr sync`
applies an edit immediately. Full key reference: [recyclarr.md](recyclarr.md).

## 16. Cleanuparr

`Cleanuparr → Settings` → add each arr (URL + API key) and each download client
(URL + credentials). It only calls APIs: stalled/slow/ratio queue removal, malicious
file cleanup, orphaned `.partial` cleanup. Without those entries it has nothing to
act on.

## 17. Storyteller

No integration exists on either side (see `hms.md`). Books are uploaded through its
UI or copied onto the host into `<data>/media/storyteller` / `<data>/downloads/storyteller`
(mounted at `/media/storyteller` and `/downloads/storyteller`) and imported from
there.

## What never needs wiring

| Pair | Why not |
|---|---|
| arr → Jellyfin | Jellyfin only reads `/media`; the arrs put files there |
| Jellyfin → Bazarr/Subgen | both write subtitle files into the media tree |
| Prowlarr → SABnzbd/qBittorrent for automation | the arrs hand releases to the client themselves |
| Bazarr ↔ Whisparr | unsupported; Subgen covers it |
| Storyteller ↔ Bindery | no API, no drop-folder contract |

## Failure modes

| Symptom | Cause |
|---|---|
| `Add Indexer` list spins forever | Prowlarr blocks on the indexer-definition fetch; see the network note in `hms.md` |
| `Test` says "Trial Account Only" | indexer account tier, not a credential error |
| Root folder dropdown empty in Seerr | the arr has no root folder yet (§6) |
| Download completes but the arr never imports | category missing in the client, or the client reports a path the arr cannot see (should be impossible with the shared `/data`) |
| Bazarr "cannot find file" | stale path mapping from before the unified mount — delete the rows |
| Jellyfin "error saving the TV provider" | tuner URL without `/hdhr`, or Dispatcharr has no channels |
| Indexer added but absent in Sonarr | indexer carries a tag and the app does not (§3) |
| Feishin cannot reach the server | container name typed into a browser field (§14) |

## Verification checklist

- [ ] Every arr: `Settings → Indexers` lists `<indexer> (Prowlarr)`.
- [ ] Every arr: root folder shows `accessible` and the expected `/data/media/...` path.
- [ ] Every arr: download client `Test` green, category matches §5.
- [ ] SABnzbd: `Config → Categories` contains all eight names with folders.
- [ ] A test grab completes under `/data/downloads/complete/<category>/` and imports.
- [ ] Prowlarr: FlareSolverr proxy is green; only the intended indexers carry its tag.
- [ ] Bazarr: both Radarr and both Sonarr entries green, no path mappings.
- [ ] Seerr: each server `Test` green; the request can pick a root folder.
- [ ] Seerr: Jellyfin sign-in works with a Jellyfin account.
- [ ] Jellyfin: Live TV shows channels and the guide has data.
- [ ] Bindery: `Queue` moves from Wanted to Imported; the file appears in CWA's ingest
      folder (cwa) or in `/audiobooks` (abs).
