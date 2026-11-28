# Dispatcharr configuration

## Sources, providers and profiles

`sources.yml` declares each upstream M3U provider, the profile that receives its
auto-synced channels, and the optional XC users. Each provider names a
`playlist` file (resolved against the generated data root) or a remote `url`,
plus an optional `auto_sync` flag (default true). Every provider owns a
subdirectory named after it (`iptv-org/`) holding its operator policy and
stream pins; the deploy generates the metadata, playlists and lineup manifest
under `.cache/iptv/<host>/<provider>/`, then renders the base playlist to a
static M3U, creates or updates the Dispatcharr M3U account, ensures the profile
exists, enables auto channel sync on the account's groups and refreshes it.
Unchanged playlists are not re-uploaded.

A profile is a named channel lineup served at `/output/m3u/<Profile>` and
`/output/epg/<Profile>`. The provider's base profile is its `profile`
(`iptv-org`); each lineup key from the manifest is prefixed with it, giving
`iptv-org.AE` and `iptv-org.AE.Animation`. Every level is separated by a dot: it
is unreserved in RFC 3986 (never percent-encoded), reads as a namespace level,
and neither provider names nor generated keys contain one, so the levels stay
unambiguous. The provider prefix keeps profiles apart when a second provider is
added. Profiles are Dispatcharr state, created and reconciled from these files;
a profile does not duplicate a channel, so a channel keeps one identity (and one
channel number) across every profile that lists it.

- Every channel entry needs `name`, `tvg_id` and `url`; `group`, `country`,
  `language` and `logo` are optional (`group` becomes the M3U `group-title`).
  `chno` is the channel number the deploy assigns (see below).
- `alt_urls` lists further stream URLs for the same channel. They are not
  imported as M3U entries (Dispatcharr would create one channel per URL); the
  deploy attaches them to the channel after its primary stream so Dispatcharr
  fails over when the primary is dead. Only HTTP(S) URLs are used, duplicates
  and the primary URL are dropped, and a `Referer` mapping rewrites them like
  the primary. A channel keeps at most `dispatcharr_failover_max_streams`
  streams in total (default 3, in declaration order). `metadata.yml` is regenerated
  from upstream: keep the field in that pipeline or re-add it after a refresh.
- `tvg_id` must match a channel id in the generated guide list for
  `epg_janitor` to match it; channels the guide does not cover keep no EPG
  assignment and the panel shows its built-in dummy programmes.
- The generator sorts every playlist alphabetically by channel name (leading
  punctuation is ignored) and writes `chno` from that order. The deploy renders
  `tvg-chno` from it and sets the account's groups to `provider` numbering, so
  Dispatcharr numbers the channels 1..N in that same alphabetical order.
- When `apps.hms.epg.enabled` is on, the deploy creates the `epg` XMLTV source
  (`http://epg:3000/guide.xml`).
- Channels added in the UI are not persisted here; mirror them back into the
  matching playlist, otherwise a stack rebuilt without its `dispatcharr_data`
  volume loses them.
- `<provider>/playlist-policy.yml` and `<provider>/stream-overrides.yml` are
  operator inputs. The deploy regenerates the provider's metadata, base
  playlist, lineups, manifest and the guide list under
  `.cache/iptv/<host>/`, and reads only those generated files; nothing
  generated is written into `host_vars/`.

## Xtream Codes clients

A player that speaks Xtream Codes (most iOS/tvOS/Android IPTV apps) authenticates
with a **Dispatcharr user**: the username is the account name and the password is
that user's `xc_password` (its "API & XC" tab), not the UI login password. Declare
those users in `sources.yml`:

```yaml
xc_users:
  - name: xc-full                    # no profiles => every channel the level permits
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

Each password is generated once and kept in `vault_dispatcharr_xc_password`
(read it with `make print HOST=<host>`). When the vault holds no value for a
declared user but the panel account already has an `xc_password`, the deploy
**adopts the panel's value** into the vault instead of generating a new one, so a
rewritten or incomplete vault cannot log out players that are already configured.
Only an explicit value in the vault rotates the credential: the deploy then
prints the affected users, and every player has to be pointed at the new
password. Adding a user is the one case that generates a password (the panel has
none yet).

Dispatcharr limits failed XC credential attempts per client IP (10 per minute on
the pinned 0.33 image) and locks that IP out for a minute, writing a single
HIGH-priority inbox notice: *XC authentication rate limit triggered*. The notice
means a client kept presenting a wrong or outdated password; it is not a server
fault. Find the IP in the panel under **Stats → System Events** (`login_failed`,
reason `XC auth rate limited`) or with `docker logs dispatcharr | grep "XC auth
rate limited"`. Fix the player's stored username/password (username = the XC
user, password = `vault_dispatcharr_xc_password[<name>]`) and dismiss the notice;
the lockout expires on its own.

## Remote M3U providers

A provider either renders a local playlist (`playlist:`) or points at a remote
M3U (`url:`), never both:

```yaml
providers:
  - name: provider-x
    url: https://example.com/playlist.m3u
    profile: Provider
    auto_sync: true
    lineups_file: iptv-org/lineups.yml   # optional
```

The deploy creates the Dispatcharr M3U account with that URL, re-points it when
the URL changes, refreshes it, assigns its groups to the profile and reconciles
its lineups like any other provider. Its guide coverage depends on `epg_janitor`
matching the channel name to a configured EPG source; a channel it cannot match
keeps no EPG assignment and the panel shows its built-in dummy programmes.

## Following upstream iptv-org

`<provider>/metadata.yml` is a generated, point-in-time snapshot under
`.cache/iptv/<host>/<provider>/`: the deploy derives the playlists, the guide
list and everything Dispatcharr receives from it. It is fetched when absent;
delete it (or run `scripts/apps/iptv.sh metadata`) to pick up an upstream
change. To follow an iptv-org update:

1. Regenerate the provider's `metadata.yml` with the pipeline that produced it (same fields:
   `name`, `tvg_id`, `group`, `country_code`, `country`, `language`, `languages`,
   `logo`, `url`, `epg: {site, site_id, lang}`). Keep the EPG mapping for
   existing channel ids. The metadata is the complete upstream list: every
   channel that has at least one stream is written, with its channel identity,
   classification, the selected stream and its guide mapping. The generator
   drops a channel only when upstream offers no stream at all. `languages` is
   the selected feed's ISO 639-3 code list.
2. `HOST=<host> scripts/apps/iptv.sh playlists` — rewrites the provider's base
   playlist, country and country/category lineups, `lineups.yml` and the guide
   list under `.cache/iptv/<host>/`, and prunes generated files that are not
   part of the current run. The base omits streams whose scheme is not HTTP(S),
   because Dispatcharr cannot import them.
3. `make deploy TAGS=epg,dispatcharr` — imports new streams, drops removed ones,
   updates names/logos, remaps the guide and reconciles the profiles.

Channel ids that leave the catalog disappear from the playlists and are removed
from Dispatcharr by the channel sync; new ids are created with the next free
channel number. The EPG mapping of a channel is whatever `epg:` says, so a
refresh is also the way to correct a guide site.

## Stream overrides

The catalog is a point-in-time snapshot of public sources, and some of them stop
working while the channel itself still exists: a dead endpoint, an ISP-only CDN
the host cannot reach, or a DRM-protected playlist. `<provider>/stream-overrides.yml`
pins a known-good stream for those channels without editing the generated
playlists:

```yaml
overrides:
  ExampleChannel.xx@SD:
    - https://stream.example.com/live.m3u8
  AnotherChannel.xx@SD:
    streams:
      - https://stream.example.com/live.m3u8
      - https://backup.example.com/live.m3u8
    replace: true
```

- The key is the channel's `tvg_id` exactly as it appears in `metadata.yml` /
  the playlist, or the channel id without its feed (`ExampleChannel.xx`), which
  resolves to the catalog's main feed. `aliases` lists earlier `tvg_id` values
  so a feed rename keeps the pin attached.
- A value is one URL, a list of URLs, or a mapping with `streams`, an optional
  `replace`, optional `fallback_to_original`, `aliases` and the lifecycle fields
  `reason`, `verified_at`, `review_after`, `expected_name`, `expected_group`.
  Only HTTP(S) URLs are accepted.
- Pins keep their declared order: the first is the channel's primary `url`, the
  rest become `alt_urls` fallbacks after it. With `replace: true` the catalog
  streams are dropped; without it they stay as fallbacks behind the pins.
  `fallback_to_original` (default true) keeps them when an audit found every pin
  dead.
- Overrides are applied after the dead/excluded-host filter, so a host in
  `dead-hosts.txt` or `exclude_stream_hosts` cannot remove a pin. They are also
  applied by the host refresh timer, so they survive `metadata.yml` updates.
- The file is optional; without it the playlists use the catalog streams only.

`HOST=<host> scripts/apps/iptv.sh playlists` is the validation path and fails on
a pin the catalog cannot resolve; `OVERRIDES_STRICT=0` skips it instead. The
host refresh always skips an unresolvable pin with a warning, so a stale pin
cannot stop the daily update. Both write `stream-overrides-report.yml` with the
run's `applied`, `resolved`, `missing`, `ambiguous`, `expired`,
`identity_changed`, `dead_pins` and `fallback_to_original` entries.

`HOST=<host> scripts/apps/iptv.sh audit-overrides` checks the pins against the
current `metadata.yml` and writes `stream-overrides-audit.yml`; it exits
non-zero on a missing or ambiguous pin, an identity drift, or (`PROBE=1`) a
pinned URL `ffprobe` cannot read. `FAIL_EXPIRED=1` also fails a passed
`review_after`. The deploy stages the audit next to the pins, so the refresh
skips the dead URLs.

Regenerate the playlists after editing the file (`HOST=<host>
scripts/apps/iptv.sh playlists`), then deploy again. An override URL is fetched
by Dispatcharr (the Proxy/FFmpeg path) exactly like a catalog stream; map its
host in `referers.yml` when it needs a `Referer`.

## Country and category lineups

`<provider>/playlist-policy.yml` controls the lineup dimensions:

- `country_lineups: all` derives one country lineup per country code in the
  catalog, however few channels it holds. A list keeps the named buckets and
  sends every other country to `Others`. Each country playlist is
  `playlists/playlist-<country>.yml` under the generated data root.
- `country_category_lineups` adds the country+category lineups: `countries`
  lists the buckets, `categories` lists the categories to keep in them, matched
  case-insensitively against the channel group (`all` keeps every category).
  Omit the mapping to generate no country/category lineups. They are
  `playlists/playlist-<country>-<category>.yml`.

Every channel name carries its two-letter country code as a prefix
(`[US] CNN`). The code comes from a country named at the start or end
of the channel name (`NTD TV Canada` → `[CA]`), then the channel id's feed
(`RTRPlaneta.ru@US` → `[US]`), otherwise the catalog country; upstream names are
left untouched (`MTV (Germany)` becomes `[DE] MTV (Germany)`). The base
`playlists/playlist-full.yml` holds the same channels in alphabetical order.

`country_overrides` in the policy pins the code for a channel whose brand
carries a country word without belonging to that country:

```yaml
country_overrides:
  NTDTVChina.us@SD: US   # a US channel whose name ends with "China"
```

An id the catalog does not carry, or a code the catalog does not use, fails the
run.

`radio_channels` lists audio-only `tvg_id`s; the refresh assigns them an
`FFmpeg (Radio)` profile that adds a synthetic black video track, because the
panel's live proxy buffers MPEG-TS chunks and stalls on an audio-only chain:

```yaml
radio_channels:
  - ExampleRadio.us@SD
```

`epg_exclude_sites` lists iptv-org/epg site slugs the pinned image does not
ship. The generator drops their channels from `epg/channels.yml`, so a catalog
entry for a site the image cannot load does not fail the `epg` deploy; remove
the entry once the image supports it.

## Honk routing lists

`.config/dispatcharr/honk/` holds the two operator lists the routing generator
reads; the `22/23-iptv-routing.dae` fragments next to them are generated output:

- `iptv-routing-exclude.txt` — exact hosts (or `*.suffix`) delegated to the broad
  `geosite`/`geoip` rules instead of getting an exact rule.
- `iptv-direct-hosts.txt` — hosts and `*.suffix` families pinned to `direct`
  (a redirect target that only appears at playback time, e.g. a GSLB answer).
- `iptv-shared-hosts.txt` — hosts and `*.suffix` families pinned to the shared
  routing group (`SHARED_GROUP`, default `IPTV`). A host that serves channels of
  several countries cannot be split per channel, so it takes that manually
  selected group; pin a brand here when its real stream host only appears after a
  redirect (Pluto's `jmp2.uk` → `ipv4.pluto.tv` → `*.plutotv.net`).
- `iptv-group-hosts.txt` — `<host|*.suffix> <GROUP>` lines that pin a host to one
  named group, overriding the derived one. The group must be a
  `googledns_<group>` upstream declared by the router (or `direct`). Use it when
  the shared group cannot reach a country-restricted channel on the same host.

```
HOST=<host> DEFAULTS=<router>/00-default-routing.dae RESOLVE=1 \
  scripts/apps/iptv.sh routing
```

The fragments are copied into the OpenWrt project's `.config/honk/` for
deployment. `SHARED_GROUP` names the group (default `IPTV`): a host used by
channels of one country takes that country's group, a host used by several
countries takes the shared group, and the two list files above narrow the
exceptions. Guide-site hosts are added from the channels' `epg.site`: a site
whose channels all belong to the minor groups lands in the minor fragment,
otherwise in the major one, and every guide host leaves through the shared
group; `iptv-guide-hosts.txt` pins a site to `major` or `minor` when that
classification is wrong. The escape-hatch group must exist in the router's
`00-default-routing.dae` as `googledns_<name>` (and its `policy: select` group in
`subscription.dae`).

`sources.yml` points the provider at the generated `lineups.yml`:

```yaml
lineups_file: lineups.yml
```

The deploy creates one profile per entry (`US`, `US.News`) and
enables exactly that playlist's channels in it, so a player filters by choosing
the profile URL (`iptv-org.US`). Profiles are kept in
channel-name order: when the declared set changes, the deploy recreates them so
Dispatcharr lists them alphabetically instead of appending the new one at the
end. Only the account's own profiles (`<account>` and `<account>.*`) are
managed; a profile created in the UI under another name is left alone.
Regenerate the playlists after editing the policy
(`HOST=<host> scripts/apps/iptv.sh playlists`), then deploy again. The generator prunes
generated files that are not part of the current run and leaves any hand-written
file alone.

Do not load a lineup as its own M3U account: Dispatcharr keys a stream by its
URL and a second account would silently import zero channels.

## Referer proxy

Some public streams reject a request without a `Referer` header. Dispatcharr
does not send one, so those channels fail even when the source is healthy. The
`nginx-iptv` component is a private nginx container on `hms_net` that fetches
the mapped upstream with a `Referer` and serves the manifest and its segments
back to Dispatcharr.

The operator owns the map at
`inventory/host_vars/<host>/.config/nginx-iptv/referers.yml`:

```yaml
proxy_base: "http://nginx-iptv"
mappings:
  - id: "example-channel"
    scheme: "https"
    host: "stream.example.com"
    path: "/live/"
    referer: "https://www.example.com/"
    channels:
      - "ExampleChannel.xx@SD"
```

- `path` is the upstream prefix to proxy; it must be empty or start and end
  with `/`. Match the stream's directory, not only the manifest file, so
  relative segment URLs stay behind the proxy.
- `id` must be unique and match `[a-z0-9-]+`; it is the first path segment on
  the proxy.
- `proxy_base` is the container name on `hms_net`. It is not published on the
  LAN: Dispatcharr runs inside the same Docker network.
- Optional `user_agent` and `cookie` fields add those request headers too.
- `cf: true` delegates the cookies/User-Agent to `flaresolverr-dispatcharr-bridge`; set
  `solve_path` to the manifest path (not only the directory) and list the host
  under `.config/flaresolverr/clients/dispatcharr.yml`. See
  `.config/flaresolverr/README.md`. FlareSolverr can still fail on a host that
  binds `cf_clearance` to the browser TLS/JS fingerprint; header injection
  alone does not beat that.
- The longest matching `scheme://host` + `path` wins.

`HOST=<host> scripts/apps/iptv.sh playlists` rewrites every matching stream URL to
`http://nginx-iptv/<id>/<rest>` and writes the normalized map to
`referer-proxy.json`. The deploy starts `nginx-iptv` when the map has at least
one entry and removes it when the list is empty. Because the generated
playlists carry the proxy URL, Dispatcharr uses it without any extra header
configuration.

Limits:

- The proxy adds a `Referer` only. Token/signature refresh, DRM, login/session,
  anti-bot challenges and non-HTTP protocols need a different mechanism.
- A manifest that points at a different host is not rewritten. If the player
  fetches segments directly (Redirect stream profile), the proxy must be
  reachable by the player; the default Proxy/FFmpeg path keeps it internal.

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

The output playlist and guide use the channel's stable `tvg_id` as the id. The
client must reload **both** after a lineup change: an old playlist paired with a
new guide maps channels by shifted channel numbers and shows another channel's
programmes. `?tvg_id_source=channel_number` restores the numeric ids.

The deploy creates the guide source before the M3U accounts. `epg_janitor`
`auto_match` assigns entries by name/callsign within the `epg` source; a channel
the guide does not cover keeps no EPG assignment, so Dispatcharr's built-in
dummy programmes apply. A guide entry without programme data in the current
window is not assigned (`allow_epg_without_programs: false`) and is retried on
the next scheduled pass, so a guide that is still filling is not cleared
permanently.

## Plugin configuration

`plugins.yml` supplies the settings the deploy merges into the plugins listed in
`apps.hms.dispatcharr.install_plugins`. It is read by
`roles/hms/tasks/dispatcharr_plugins_tasks.yml` whenever Dispatcharr is deployed.
The plugin code itself is installed by the deploy through the Dispatcharr API;
this file does not install it.

- The plugins to install are declared in `install_plugins`; their exact release
  pins live in `roles/hms/vars/main.yml` (`dispatcharr_plugin_versions`), not in
  this file. The deploy installs every declared plugin that is missing or at a
  different version, then uninstalls every installed plugin that is not
  declared.
- Settings entries for plugins that are not installed are ignored; they are not
  deleted from this file.
- Installation uses a dedicated `api` service account; its password
  is generated once into `vault_dispatcharr_api_key` (sent as `X-API-Key`), so no UI setup or
  operator credential is required.
- Only plugins whose `plugin.json` declares `fields` expose provisioning-safe
  settings; the rest keep their own storage and are listed with `settings: {}`.
- Settings are merged, so omitted keys keep whatever the UI has stored.
- The file is optional: without it the app defaults stay untouched. A malformed
  manifest fails the deploy; a settings entry for a plugin that is not installed
  is ignored.
- The file lives under the hidden `.config/` directory so Ansible's host_vars
  loader does not read it as inventory variables.
