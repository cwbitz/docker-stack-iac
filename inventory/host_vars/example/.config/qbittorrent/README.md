# qBittorrent per-host content

`qBittorrent.conf` is application state the app rewrites, so its settings belong
in the UI. The one host-side file is:

- `macvlan-default-route.sh` — copied to `custom-init/10-macvlan-default-route.sh`
  and executed by the linuxserver init when `apps.hms.qbittorrent.use_macvlan`
  is on. It sets the default route through the macvlan gateway; fill in this
  host's macvlan address and gateway. Without the file, a macvlan deployment
  fails before the container starts.
