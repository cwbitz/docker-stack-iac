# SABnzbd per-host content

`sabnzbd.ini` is application state on the `sabnzbd_config` volume; the role edits
it in place (host whitelist, local ranges, URL base) and the rest belongs in the
web UI. The one host-side file is:

- `macvlan-default-route.sh` — copied to `custom-init/10-macvlan-default-route.sh`
  and executed by the linuxserver init when `apps.hms.sabnzbd.use_macvlan`
  is on. It sets the default route through the macvlan gateway; fill in this
  host's macvlan address and gateway. Without the file, a macvlan deployment
  fails before the container starts.
