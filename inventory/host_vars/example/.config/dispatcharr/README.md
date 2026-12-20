# Dispatcharr configuration

`config.yml` is the whole operator surface for Dispatcharr: the M3U providers,
the XC users, the plugin settings, the custom channel profiles, the channel
groups and the channel name policy. The deploy reads it and converges the panel
through the API.

## Providers

A provider is a remote M3U URL:

```yaml
providers:
  - name: iptv-org
    url: https://iptv-org.github.io/iptv/index.m3u
    backup_streams:
    - https://iptv-org.github.io/api/streams.json
    - https://raw.githubusercontent.com/best-fan/iptv-sources/main/cn_cctv.m3u8
    profile: iptv-org
    auto_sync: true
```

- `name` is the M3U account name; `url` is the upstream playlist the deploy
  fetches.
- `include` optionally keeps only entries whose display name matches a regex.
  This lets a second provider import a small subset of a large playlist.
- `stream_profile` optionally pins every channel from this provider to one
  stream profile, overriding the per-chain choice. Use
  `FFmpeg (loop, guarded)` for a VOD playlist that should replay as a channel.
- `backup_streams` is an optional HTTP(S) URL or list of URLs. Two source shapes
  are supported: an iptv-org API `streams.json` list, grouped by
  `channel`/`feed`; and an M3U playlist, mapped by exact `tvg-id` or by the
  normalized channel name. The index playlist carries exactly one URL per
  `channel@feed`; the backup sources list the alternates. Dispatcharr creates
  one channel per playlist entry, so the deploy does not append the alternates
  to the M3U (that would create duplicate channels). Instead, after the import
  it creates a managed custom stream for each extra URL and patches the
  matching channel's stream list: primary first, alternates next, slate last.
  Managed backups carry a `[backup]` suffix so the script can prune a URL that
  disappears from the sources. An M3U source is attached as-is; the source's
  `referrer`/`user_agent` enters the same header map the guarded profiles read.
  Only a channel that the main provider already imported receives backups; a
  channel present only in a backup source is ignored. Leave it empty to import
  only the playlist's own URLs.
- Several providers may share one `profile`; each provider still creates its
  own channels. Avoid overlapping playlists, because channels are not deduped
  across accounts.
- With `channel_groups.single_category` (the default) or a `backup_streams`
  URL, the deploy imports a rewritten local copy with one category per channel
  (see **Channel groups**); the account reads
  `/data/import/config/<name>.m3u` from the panel volume. With both switches
  off, the account imports the URL as-is.
- `profile` is the channel profile that receives the account's channels. The
  deploy creates it empty, assigns every account group to it with provider
  numbering, enables auto channel sync and refreshes the account.
- `auto_sync` (default true) enables and assigns the account groups. Set it to
  false to import the streams without adding them to the base profile.
- Names must be unique and match `[A-Za-z0-9._-]+`; profiles may be shared by
  several providers.
- The account is a plain M3U account (`Account Type: STD`), never XC: a static
  playlist has no `player_api.php`.

An account created by hand is outside the managed set and is left alone. An
account whose provider disappears from this file is removed together with its
base profile.

## Channel groups

iptv-org joins a channel's categories with `;`
(`group-title="Animation;Kids;Religious"`). Dispatcharr treats that as one
group name, so the deploy rewrites the source before import:

```yaml
channel_groups:
  single_category: true
  sort_by_name: true
  prefer: []
```

- Only a multi-value group is rewritten; a single value (a country, a manually
  curated list) is left untouched.
- `prefer` lists categories tried first when a channel has several; otherwise
  the first source category wins.
- `single_category: false` keeps the source groups.
- `sort_by_name: true` orders the imported entries by the effective display name
  (`[CC] Name`, the same normalization `channel_names` applies) and writes a
  sequential `tvg-chno`; Dispatcharr's Provider numbering then yields one
  globally alphabetical channel list.
- Each auto-sync group keeps Provider numbering and parks its unused fallback
  number above the numbering range (`500000 + group id`), so the group editor's
  range warning clears: no configured fallback overlaps a real channel, and
  every stream carries a provider number.
- The rewritten file is fetched into the panel volume on every deploy; the
  account refreshes only when its checksum changed.
- A compound group left empty by an earlier upstream import disappears when
  Dispatcharr prunes stale groups (its `stale_stream_days` retention).

## XC users

A player that speaks Xtream Codes (most iOS/tvOS/Android IPTV apps) authenticates
with a **Dispatcharr user**: the username is the account name and the password is
that user's `xc_password` (its "API & XC" tab), not the UI login password.

```yaml
xc_users:
  - name: xc-full
    profiles: [iptv-org]
  - name: xc-kids
    profiles: [iptv-org.kids]
    stream_limit: 2
```

The deploy creates each account as a **Standard** user (no admin/API access, no
UI password), generates a password in the `vault_dispatcharr_xc_password` mapping
(keyed by user name), sets it as the account's `xc_password`, and assigns the
listed profiles. A Standard user only sees channels enabled in its profiles — the
XC live list, categories, EPG and the stream URLs are all scoped to them.
**An omitted `profiles` list means every profile, including optional adult
profiles; list the intended profiles explicitly.** Upserts are idempotent: an
existing account is updated in place, a missing one is created.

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
the pinned image) and locks that IP out for a minute, writing a single
HIGH-priority inbox notice: *XC authentication rate limit triggered*. The notice
means a client kept presenting a wrong or outdated password; it is not a server
fault. Find the IP in the panel under **Stats → System Events** (`login_failed`,
reason `XC auth rate limited`) or with `docker logs dispatcharr | grep "XC auth
rate limited"`. Fix the player's stored username/password (username = the XC
user, password = `vault_dispatcharr_xc_password[<name>]`) and dismiss the notice;
the lockout expires on its own.

## Channel profiles

A profile is a filtered view over the same channels: numbers, guide and streams
are shared, so a channel never duplicates. Next to each provider's base profile,
`channel_profiles` builds extra profiles from iptv-org's dimension playlists.
Each dimension (`categories`, `countries`, `languages`) is a **union**, and the
declared dimensions are **intersected**. Exclusions subtract afterwards:

```yaml
channel_profiles:
  iptv-org.kids:
    categories: [animation, education, family, kids]
    countries: [US, CA, UK, AU, NZ, IE, SG]
    exclude_names: ["south ?park"]
```

This yields `(Animation ∪ Education ∪ Family ∪ Kids) ∩ (US ∪ CA ∪ UK ∪ AU ∪ NZ ∪ IE ∪ SG)`,
minus any channel whose effective name matches an `exclude_names` regular
expression.

- The keys must not reuse a provider's base profile (that profile belongs to the
  account sync).
- At least one of `categories`, `languages` or `countries` is required; every
  value accepts a list or a comma-separated string. Slugs are lowercased for the
  URL (`countries: [US]` reads `countries/us.m3u`).
- `scripts/build_profile_channels.py` applies the map on every deploy. It reads
  `categories/<slug>.m3u`, `languages/<slug>.m3u` and `countries/<cc>.m3u` from
  `https://iptv-org.github.io/iptv`, computes the selection, enables exactly that
  set in the profile and disables the rest. Only a profile whose membership
  changed is rewritten.
- `exclude_categories` subtracts another category playlist. It only matters when
  a selected category is broad enough to also contain channels from that
  category; with explicit `animation`/`education`/`family`/`kids` it is
  redundant.
- An empty intersection fails the run instead of emptying the profile; a bad
  slug or regex fails with the offending value.
- The source is iptv-org's generated playlists (`https://iptv-org.github.io/iptv`),
  built from its public channel/stream catalog; the ids are the same `tvg-id`s
  the imported M3U carries.

The profile is served at `/output/m3u/<profile>` and `/output/epg/<profile>`
(and through Traefik at the same path); a player chooses it by URL.

## Channel names

```yaml
channel_names:
  format: "{cc}>{name}"
  overrides: {}
```

`format` prefixes the country code and strips an existing `[CC]` prefix plus
`(1080p)`/`(720p)`/`[Geo-blocked]`/`[Not 24/7]` suffixes. The `CC>` prefix
sorts alphabetically in IPTV clients that ignore bracketed tags. The code comes from a
country named in the channel title (`Pluto TV Cult Films (Germany)` with
`.de@GB` → DE), then from the `tvg_id` feed (`ThePetCollective.us@Australia` →
AU), then from the `tvg_id` country suffix (`TCM.us@East` → US), then an
existing `[CC]` prefix. A title that names more than one country (`AXN Black
(United States) Hungary`) is ambiguous and falls through to the feed. A single
title country wins over a contradicting feed; use an override when a title names
a country as content rather than as its origin. Country names are also recognised
in the spellings and spacing iptv-org uses (`Czechia`, `Turkiye`, `Magyar`,
`CzechRepublic`) and with a leading or trailing quality tag (`ArgentinaHD`). A
two-letter token counts only when it really is a country code, so a region or
language token (`ABCTV.au@SA`, `CuriosityNOW.de@EN`) and a title code the feed
does not repeat (`Funny AF`) fall through. `overrides` maps a `tvg_id` to a
verbatim name:

```yaml
channel_names:
  format: "{cc}>{name}"
  overrides:
    TCM.us@East: "[US] Turner Classic Movies"
```

`scripts/apply_channel_names.py` writes the name through the panel's native
channel override for auto-created channels, so it survives the next M3U sync,
and patches the row name for the rest. Each run recomputes the name from the
row's freshly synced name, so an upstream rename or feed change reaches the
override on the next sync; until then the override keeps the name stable. A
channel whose effective name already matches is not written, so a converged host
reports no change.

## Stream profiles

Every imported channel is assigned a guarded stream profile by
`scripts/assign_stream_profiles.py`:

- `yt-dlp (guarded)` for YouTube live pages;
- `FFmpeg (headers, guarded)` when any stream in the channel chain is non-HLS
  and at least one carries a `Referer` or `User-Agent`;
- `FFmpeg (guarded)` when any stream in the chain is non-HLS;
- `FFmpeg (loop, guarded)` only when a provider pins it with
  `stream_profile`; it loops a finite VOD HLS source and is not a substitute
  for a live source;
- `Streamlink (headers, guarded)` when every stream is HLS/DASH and at least
  one carries a `Referer` or `User-Agent`;
- `Streamlink (guarded)` for the remaining HLS/DASH channels.

The profile is chosen for the whole channel chain, not the first URL: a
non-HLS alternate forces FFmpeg, and a header on any alternate forces the
header wrapper, because Dispatcharr currently applies one channel profile to
every stream. A YouTube URL is ignored for that choice when another stream
exists, since yt-dlp cannot play the HLS/TS alternate.

The guarded profiles are rendered from
`roles/hms/templates/dispatcharr/stream-profiles.yml.j2`; each wraps the real
command with `scripts/stream_guard.py`, which forwards the MPEG-TS unchanged and
fails over when neither audio nor video has arrived within `stream_guard.grace`
seconds (default 15). A genuinely video-only or audio-only source is relayed
unchanged. The slate URL is relayed without the gate. The header map is written to
`/data/import/config/stream-headers.json`. The script also sets the panel's
`is_radio` flag for channels marked radio or named "radio", and only patches a
channel whose profile or flag differs.

## Referer proxy

Some public streams reject a request without a `Referer` header. Dispatcharr
does not send one, so those channels fail even when the source is healthy. The
`nginx-iptv` component is a private nginx container on `hms_net` that fetches the
mapped upstream with a `Referer` and serves the manifest and its segments back to
Dispatcharr.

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
- `id` must be unique and match `[a-z0-9-]+`; it is the first path segment on the
  proxy.
- `proxy_base` is the container name on `hms_net`. It is not published on the
  LAN: Dispatcharr runs inside the same Docker network.
- Optional `user_agent` and `cookie` fields add those request headers too.
- `proxy: true` (or `sni: false`) keeps nginx-iptv's fetches behind nginx; set
  it for a mapping that needs SNI-off or a certificate override.
- The longest matching `scheme://host` + `path` wins.

The import rewrites every matching source-M3U URL to
`http://nginx-iptv/<id>/<rest>` while it builds the header map, so Dispatcharr
uses the proxy without any extra header configuration. The deploy starts
`nginx-iptv` when the map has at least one entry and removes it when the list is
empty.

Limits: the proxy adds a `Referer` only. Token/signature refresh, DRM,
login/session, anti-bot challenges and non-HTTP protocols need a different
mechanism. A manifest that points at a different host is not rewritten: nginx
fetches the manifest, and absolute upstream segment URLs stay upstream.

## Guide and output ids

The guide comes from the `epg` stack (`http://epg:3000/guide.xml`). Its channel
ids are iptv-org `tvg_id`s, which the imported M3U also carries, so the deploy
maps each channel to the guide entry with the same `tvg_id`, repairs a binding
that points at another entry, and clears one whose channel has no guide entry.

The M3U/EPG output ids use Dispatcharr's upstream default (`channel_number`):
the XC player API's `epg_channel_id` is also the channel number, so an XC client
pairs them natively. A client that pairs the M3U `tvg-id` with the XMLTV channel
id must add `?tvg_id_source=tvg_id` to **both** its playlist and its guide URL.
`gracenote` emits the TMS/Gracenote station id and is not used by iptv-org/epg.
`tvg_id_source` only changes the output ids; it never affects playback.

The deploy renumbers channels into `[CC]`-name order, so numeric ids shift on
the first import and whenever that order changes. An M3U + XMLTV client with a
cached guide then pairs the new numbers with the old guide and shows another
channel's programmes (a real case: `[BE] ACTV` at its new number showed the old
guide entry for `[TG] AC TV`). For such clients use `?tvg_id_source=tvg_id` on
both URLs so the pairing uses the stable `tvg_id` (`ACTV.be@SD`); XC clients keep
numbers and must reload **both** after a renumber.

## Honk routing lists

`.config/dispatcharr/honk/` holds the operator lists the routing generator reads;
the `2*`/`4*` fragments next to them are generated output:

- `iptv-routing-exclude.txt` — exact hosts (or `*.suffix`) delegated to
  `99-custom-routing.dae` or the default fallback instead of getting an exact
  rule.
- `iptv-direct-hosts.txt` — hosts and `*.suffix` families pinned to `direct`
  (a redirect target that only appears at playback time, e.g. a GSLB answer).
- `iptv-shared-hosts.txt` — hosts and `*.suffix` families pinned to the shared
  routing group (`SHARED_GROUP`, default `IPTV`). A host that serves channels of
  several countries cannot be split per channel, so it takes that manually
  selected group; pin a brand here when its real stream host only appears after a
  redirect (Pluto's `jmp2.uk` → `ipv4.pluto.tv` → `*.plutotv.net`).
- `iptv-group-hosts.txt` — `<host|*.suffix> <GROUP>` lines that pin a host to one
  named group, overriding the derived one. The group must be a
  `googledns_<group>` upstream declared by the router (or `direct`).
- `iptv-guide-hosts.txt` — `<host> <GROUP>` lines for the guide sites, which must
  not depend on a manual node selection.

The scripts in `.config/dispatcharr/tools/` are operator-maintained; the deploy
does not run them. See `docs/components/hms.md` for the routing rules.

## Plugin configuration

`config.yml` supplies the settings the deploy merges into the plugins listed in
`apps.hms.dispatcharr.install_plugins`. It is read by
`roles/hms/tasks/dispatcharr_plugins_tasks.yml` whenever Dispatcharr is deployed.
The plugin code itself is installed by the deploy through the Dispatcharr API.

- The plugins to install are declared in `install_plugins`; their exact release
  pins live in `roles/hms/vars/main.yml` (`dispatcharr_plugin_versions`), not in
  this file.
- Settings for plugins that are not installed are ignored; they are not deleted
  from this file.
- Settings are merged, so omitted keys keep whatever the UI has stored.
- A malformed manifest fails the deploy.

### Slate

The `could_not_dispatch` slate is rendered by the deploy from a mapping beside
the plugin settings (the plugin itself has no text/colour field):

```yaml
plugins:
  could_not_dispatch:
    enabled: true
    slate:
      text: "Channel temporarily unavailable"
      font_size: 64
      background: "0x000000"
      foreground: "0xFFFFFF"
    settings:
      media_source: /data/could-not-dispatch.png
      ...
```

`background`/`foreground` are `0xRRGGBB`; `font_size` is 8-300. The deploy writes
the caption to `/data/.could-not-dispatch.txt`, renders a 1920x1080 PNG, and
restarts the plugin fallback whenever the slate signature changes. The plugin's
`settings` block still controls the stream and channel targeting.

## File layout

`.config/dispatcharr/` stays small: `config.yml`, `honk/` (routing lists and
generated fragments) and `tools/` (operator scripts). The deploy stages the
runtime copies under `/data/import/` inside the `dispatcharr_data` volume.
