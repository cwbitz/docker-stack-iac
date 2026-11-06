# EPG per-host content

`channels.yml` is the explicit grab list for the iptv-org/epg generator. When
the file exists and is non-empty, the role renders it into `channels.xml` and
drops `SITES`, so only the listed entries are grabbed. Without the file (or
with an empty list) the grab follows `apps.hms.epg.sites`.

```yaml
- xmltv_id: "Example.us"      # must match the playlist tvg-id
  site: "example.us"          # iptv-org/epg site name
  lang: "en"                  # optional, defaults to zh
  url: "https://example.com/example.us"
```

`xmltv_id` + `site` are required; `lang` and `url` are optional. Channel ids
that match the iptv-org playlists let Dispatcharr auto-assign the EPG.
