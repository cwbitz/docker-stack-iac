# Dispatcharr configuration

## Playlists and profiles

`playlists.yml` declares one Dispatcharr M3U account per playlist. Each entry
names a `playlist` file (resolved relative to this directory), the `profile`
that receives its auto-synced channels, and an optional `auto_sync` flag
(default true). Every provider owns a subdirectory named after its account
(`iptv-org/`) holding its catalog, policy, generated playlists and manifest;
adding a provider adds a directory plus an account entry. The deploy renders each
playlist to a static M3U, creates or updates the account, ensures the profile
exists, enables auto channel sync on the account's groups and refreshes it.
Unchanged playlists are not re-uploaded.

A profile is a named channel lineup served at `/output/m3u/<Profile>` and
`/output/epg/<Profile>`. The account's own profile is its name (`iptv-org`);
each lineup key from the manifest is prefixed with it, giving `iptv-org.AE` and
`iptv-org.AE.Animation`. Every level is separated by a dot: it is unreserved in
RFC 3986 (never percent-encoded), reads as a namespace level, and neither account
names nor generated keys contain one, so the levels stay unambiguous. The
provider prefix keeps profiles apart when a second provider is added. Profiles are Dispatcharr state, created and
reconciled from these files; a profile does not duplicate a channel, so a
channel keeps one identity (and one channel number) across every profile that
lists it.

- Every channel entry needs `name`, `tvg_id` and `url`; `group`, `country`,
  `language` and `logo` are optional (`group` becomes the M3U `group-title`).
  `chno` is the channel number the deploy assigns (see below).
- `tvg_id` must match a channel id in the guide (`.config/epg/channels.yml`) for
  automatic EPG mapping; channels the guide does not cover are pointed at the
  empty guide source by the deploy after the channel sync.
- The generator sorts every playlist alphabetically by channel name (leading
  punctuation is ignored) and writes `chno` from that order. The deploy renders
  `tvg-chno` from it and sets the account's groups to `provider` numbering, so
  Dispatcharr numbers the channels 1..N in that same alphabetical order.
- When `apps.hms.epg.enabled` is on, the deploy creates the `epg` XMLTV source
  (`http://epg:3000/guide.xml`) and the empty `noguide` source
  (`http://epg:3000/noguide.xml`).
- Channels added in the UI are not persisted here; mirror them back into the
  matching playlist, otherwise a stack rebuilt without its `dispatcharr_data`
  volume loses them.
- `<provider>/playlist-policy.yml` and `<provider>/catalog.yml` are operator
  inputs for the offline generator (`make iptv-playlists HOST=<host>
  PROVIDER=<name>`); the deploy reads only the generated `<provider>/playlist-all.yml`,
  the `<provider>/playlist-<country>[-<category>].yml` lineups, the manifest and
  `.config/epg/channels.yml`.

## Xtream Codes clients

A player that speaks Xtream Codes (most iOS/tvOS/Android IPTV apps) authenticates
with a **Dispatcharr user**: the username is the account name and the password is
that user's `xc_password` (its "API & XC" tab), not the UI login password. Declare
those accounts in `playlists.yml`:

```yaml
xc_users:
  - name: xc-all                     # no profiles => every channel the level permits
  - name: xc-us
    profiles: [iptv-org.US]
  - name: xc-kids
    profiles:
      - iptv-org.US.Animation
      - iptv-org.US.Family
      - iptv-org.UK.Kids
    stream_limit: 2
```

The deploy creates each account as a **Standard** user (no admin/API access, no
UI password), generates a password in the `vault_dispatcharr_xc_password` mapping
(keyed by user name), sets it as the account's `xc_password`, and assigns the
listed profiles. A Standard user only
sees channels enabled in its profiles — the XC live list, categories, EPG and the
stream URLs are all scoped to them. Upserts are idempotent: an existing account is
updated in place, a missing one is created.

Point the player at `https://<dispatcharr host>` (the XC API lives at
`/player_api.php`; M3U at `/get.php`, EPG at `/xmltv.php`). The client's category
list is the Dispatcharr channel groups (content type), not the country profiles.

## Remote M3U accounts

An account either renders a local playlist (`playlist:`) or points at a remote
M3U (`url:`), never both:

```yaml
  - name: provider-x
    url: https://example.com/playlist.m3u
    profile: Provider
    auto_sync: true
    lineups_file: iptv-org/lineups.yml   # optional
```

The deploy creates the account with that URL, re-points it when the URL changes,
refreshes it, assigns its groups to the profile and reconciles its lineups like
any other account. Its guide coverage depends on the tvg ids matching a configured
EPG source; the rest fall back to the empty guide source.

## Following upstream iptv-org

`<provider>/catalog.yml` is a point-in-time snapshot: the repo derives the playlists, the
guide list and everything Dispatcharr receives from it, but it does not fetch
upstream. To follow an iptv-org update:

1. Regenerate the provider's `catalog.yml` with the pipeline that produced it (same fields:
   `name`, `tvg_id`, `group`, `country_code`, `country`, `language`, `logo`,
   `url`, `epg: {site, site_id, lang}`), keeping the EPG mapping for existing
   channel ids.
2. `make iptv-playlists HOST=<host>` (optionally `PROVIDER=<name>`) — rewrites
   the provider's base playlist, country and country/category lineups,
   `lineups.yml` and `.config/epg/channels.yml`, and prunes generated files it
   no longer produces.
3. `make deploy TAGS=epg,dispatcharr` — imports new streams, drops removed ones,
   updates names/logos, remaps the guide and reconciles the profiles.

Channel ids that leave the catalog disappear from the playlists and are removed
from Dispatcharr by the channel sync; new ids are created with the next free
channel number. The EPG mapping of a channel is whatever `epg:` says, so a
refresh is also the way to correct a guide site.

## Category and country lineups

`<provider>/playlist-policy.yml` sets the country buckets and the excluded categories; the
generator applies the iptv-org categories. Every country bucket — the named
countries, everything else in `Others` — gets a country playlist
(`playlist-us.yml`), and each of its non-empty categories gets a
`playlist-<country>-<category>.yml` (`playlist-us-animation.yml`) — and every
channel name carries its two-letter country code
(`Aneflix Live (US)`). The code comes from a country named at the start or end
of the channel name (`NTD TV Canada` → `(CA)`), then the channel id's feed
(`RTRPlaneta.ru@US` → `(US)`), otherwise the catalog country; upstream names are
left untouched (`MTV (Germany)`
becomes `MTV (Germany) (DE)`). The base `playlist-all.yml` holds the same
channels in alphabetical order.

`playlists.yml` points the account at the generated `lineups.yml`:

```yaml
lineups_file: lineups.yml
```

The deploy creates one profile per entry (`US`, `US-Animation`, ...) and enables
exactly that playlist's channels in it. Profiles are kept in channel-name order:
when the declared set changes, the deploy recreates them so Dispatcharr lists
them alphabetically instead of appending the new one at the end. Regenerate the playlists after editing the policy
(`make iptv-playlists HOST=<host>`), then deploy again. The generator prunes
files it wrote previously but no longer writes, and leaves any hand-written
file alone.

Do not load a lineup as its own M3U account: Dispatcharr keys a stream by its
URL and a second account would silently import zero channels.

Jellyfin has no channel-group or country filter of its own: it shows every
channel of the profiles it is given, and tuners are merged into one guide. Point
the tuner and guide at the profile you want to watch:

| Field | Value |
|---|---|
| M3U URL | `http://dispatcharr:9191/output/m3u/iptv-org.US.News` |
| XMLTV URL | `http://dispatcharr:9191/output/epg/iptv-org.US.News` |

Mount one profile at a time, or accept that several mounted profiles appear
together in the guide.

## Guide mapping

The deploy creates the guide sources before the M3U accounts, so newly created
channels pick up their guide by exact `tvg_id`. Every channel the guide does not
cover is pointed at the empty `noguide` source, whose file declares a channel
and no programmes: the guide shows no data instead of Dispatcharr's built-in
dummy programmes. A channel with an EPG site but no programme data in the
current window shows no data the same way.

The deploy then matches the guide to channels that already existed without an
assignment (restricted to the guide's known channel ids), and points every
remaining channel at the empty `noguide` source, so no channel ever renders
Dispatcharr's built-in dummy programmes. A fresh host converges on the second
run: the guide grab fills the source asynchronously, so the first run may match
nothing.

## Plugin configuration

`plugins.yml` supplies the settings the deploy merges into the plugins listed in
`apps.hms.dispatcharr.install_plugins`. It is read by
`roles/hms/tasks/dispatcharr_plugins_tasks.yml` whenever `install_plugins` is
non-empty. The plugin code itself is installed by the deploy through the
Dispatcharr API; this file does not install it.

- The plugins to install are declared in `install_plugins`; every entry in
  `plugins.yml` needs an exact `version` pin. The deploy resolves that release
  and its SHA256 from the plugin repository and installs or downgrades to it.
- Installation uses a dedicated `api` service account; its password
  is generated once into `vault_dispatcharr_api_key` (sent as `X-API-Key`), so no UI setup or
  operator credential is required.
- Only plugins whose `plugin.json` declares `fields` expose provisioning-safe
  settings; the rest keep their own storage and are listed with `settings: {}`.
- Settings are merged, so omitted keys keep whatever the UI has stored.
- The file is optional: without it the app defaults stay untouched. A malformed
  manifest, or a settings entry for a plugin that is not in `install_plugins`,
  fails the deploy with the offending key.
- The file lives under the hidden `.config/` directory so Ansible's host_vars
  loader does not read it as inventory variables.
