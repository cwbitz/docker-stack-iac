# EPG grab list

The guide list (`channels.yml`) is generated, not operator-maintained. The
deploy derives it from the provider metadata and `playlist-policy.yml` and
writes it to `.cache/iptv/<host>/epg/channels.yml` on the control node; the
managed-host refresh regenerates the same file inside
`/data/refresh/generated/epg/channels.yml`.

Set `apps.hms.epg.sites` to grab every channel of one or more iptv-org/epg sites
without a channel list; the deploy then renders `SITES` instead of mounting
`channels.xml`. The per-channel `epg` block in the provider metadata decides
which site and `site_id` each channel uses, and `epg_exclude_sites` in
`playlist-policy.yml` drops a site the pinned image does not ship.
