# EPG grab list

The guide list is generated automatically from the running panel:

- `dispatcharr-refresh.timer` (09:30, after iptv-org's 08:00 update) reads the
  panel's effective `tvg_id`s, maps each to the first iptv-org guide entry in
  `https://iptv-org.github.io/api/guides.json` whose site the running `epg` image
  ships, and writes the stack's `channels.xml`.
- The `epg` container's daily grab (`apps.hms.epg.cron`, default 10:00) then
  reads that file; a changed list does not restart the container, so the daily
  grab is the only one.

`channels.yml` is a **bootstrap/fallback**: the deploy renders it to
`channels.xml` only when the file does not exist yet (first boot, or after the
generated file is deleted). Once the timer has written the generated list, later
deploys leave it alone. Keep it for a fresh host or to pin a fixed list; do not
hand-maintain it for normal operation.

Site-wide mode remains available: when there is neither a rendered
`channels.xml` nor a `channels.yml`, the deploy passes `apps.hms.epg.sites` as
`SITES`.

The optional `channels.yml` format (one entry per channel):

```yaml
- site: france.tv
  site_id: france-2
  lang: fr
  xmltv_id: France2.fr@SD
  name: France 2
```

`site` is required; `site_id` defaults to the site's own default, `lang`
defaults to `zh`, and `xmltv_id` is the iptv-org channel id the imported M3U
uses. The ids must match, or Dispatcharr cannot map the guide to the channel.
