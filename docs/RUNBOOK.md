# Runbook

Operational procedures for the Docker stack host(s). Setup and variables live in
[`../README.md`](../README.md); conventions and gotchas in [`../AGENTS.md`](../AGENTS.md);
per-component internals in [`components/`](components/).

## Manual verification on a disposable host

The cases `tests/` cannot cover: they need a real Docker host, real containers and
destructive steps. Run them on a throwaway host with its own inventory and vault
password file, read-only checks first, destructive ones last, and keep evidence
under `/tmp/opencode/test-run-<stamp>/artifacts/<case>/`, redacted. The expected
result is the contract — a deviation is a defect to record, not a reason to skip.

### Bootstrap and deploy

- [ ] `make dry-run` on a fresh host exits 0; the `CHANGE_ME_HOST_IP` placeholder
      is refused with `make host-init` named.
- [ ] `make host-bootstrap`: `iac` created with passwordless sudo and the
      configured keys, Docker Engine and Compose v2 present; a second run changes
      nothing.
- [ ] `make deploy`: every enabled stack is up, `make list` matches the deployed
      web UIs, and each URL answers through Traefik with a valid certificate.
- [ ] A second `make deploy` reports `changed=0` outside the documented
      non-idempotent steps.
- [ ] A disabled component is absent after deploy and its volumes/data are kept;
      re-enabling restores it without re-running the whole baseline.

### Stacks, storage and databases

- [ ] Bind mounts and data paths are owned by `data_puid`/`data_pgid` with the
      documented mode; a container that only reads its config still starts.
- [ ] The shared Postgres and Valkey come up, per-app roles/databases exist, and
      the apps connect (no `password authentication failed` in the logs).
- [ ] An app behind SSO redirects to Authentik and comes back authenticated; the
      basic-auth apps keep working.
- [ ] An arr import lands as a hardlink in the library: `stat -c '%h %i'` reports
      the same inode and a link count ≥ 2 for the download and library paths, and
      the arr log shows no `Invalid cross-device link`/`copy` fallback.
- [ ] Optional 4K/companion instances use their own root folder
      (`media/movies-4k`/`media/tvshows-4k`) and download category, and cannot
      write into the 1080p library.
- [ ] `media/books`, `media/audiobooks`, `media/podcasts` and `media/immich` are
      owned by `data_puid`/`data_pgid` (not `root`), and the book/audiobook apps
      write into them without a permission error.

### Observability, mesh and GPU

- [ ] Grafana loads its dashboards, Prometheus receives the pushed series
      (`source="agent"`), the declared registry targets are up (`source="scrape"`),
      Loki receives container logs and Tempo traces are queryable, all through Alloy.
- [ ] Adding a host's Alloy `prometheus.scrape` + `prometheus.remote_write` makes
      its series appear without changing the central config; the agent container is
      healthy and the peer is in its groups.
- [ ] On a GPU host `make bench` passes; on a host without one the target is
      skipped, and `ALLOW_FAILURES=1` reports without failing.

### Backup and restore

- [ ] `make backup` (both backends) produces an archive that can be fetched off
      the host, and the containers are running afterwards.
- [ ] Restore one named volume and one database from that archive; the app reads
      its old data and the rest of the stack is untouched.
- [ ] A truncated archive fails before stopping anything.

### Security surface

- [ ] `git ls-files` shows only `example/` under `inventory/host_vars`; `make lint`
      (gitleaks plus the privacy check) is green.
- [ ] Vault files on disk are `0600` and encrypted; `make vault-view`/`vault-edit`
      work per host and a no-op edit stays sorted.
- [ ] sudoers: `iac` passwordless, `admin` password sudo, no stray entries.
- [ ] With `firewall_enabled`: default deny, only the documented public ports open,
      and the rule set is identical on a re-run.
- [ ] With `sshd_hardening_enabled`: password login refused, keyed login works, and
      a broken verification rolls the config back.
- [ ] A `-vvv` run of the deploy shows no vault value; `docker inspect` reports a
      read-only Docker socket and no unnecessary published ports or capabilities.

### Contracts

- [ ] `AGENTS.md`, `docs/` and this runbook match observed behaviour; a
      contradiction is recorded as a defect.

## Moving an existing host to the single-mount layout

The media containers address their data as `/data/media/...` and
`/data/downloads/...` behind one `{{ data_path }}:/data` mount, and the Calibre
library lives in `media/books` instead of a named volume. An existing host keeps
its data but its app settings point at the old container paths, so run this once,
in order, with the stacks stopped. Everything below keeps the old data until the
last step — nothing is deleted.

1. Back up first (`make backup`) and stop the media stacks
   (`docker compose -p <stack> down` for `sonarr`, `radarr`, `sonarr-4k`,
   `radarr-4k`, `lidarr`, `whisparr`, `qbittorrent`, `sabnzbd`, `bindery-*`,
   `calibre_web_automated`, `audiobookshelf`).
2. Rename the flat 4K folders: `mv media/4k media/movies-4k` and add
   `mkdir media/tvshows-4k downloads/tvshows-4k` (same owner/group/mode as the
   other library dirs). A mixed `4k` tree has to be split by hand into
   `movies-4k`/`tvshows-4k`; the playbook only creates the empty directories.
3. Adopt the Calibre library:
   `docker run --rm -v calibre_web_automated_library:/from:ro -v "$PWD/media/books":/to alpine sh -c 'cp -a /from/. /to/ && chown -R 5000:5000 /to'`
   (run from the host, adjust uid/gid if `data_puid` differs). Keep the old
   volume until the library is verified, then remove it.
4. Re-run the deploy (`make deploy`), then re-point the app settings at the new
   container paths: arr root folders per the table in
   [components/hms.md](components/hms.md#shared-data-root-hardlinks-and-4k-roots),
   download-client save path `/data/downloads` plus the `movies`, `tvshows`,
   `music`, `nsfw`, `movies-4k`, `tvshows-4k` categories, Bindery
   `import.drop_folder`/`cwa.ingest_path` under `/data/...`, and the Calibre
   library page path `/calibre-library` (unchanged) after the library moved.
5. Verify a hardlink import (see the checklist above), then delete the leftover
   `media/4k`/`downloads/4k` directories and the `calibre_web_automated_library`
   volume.
