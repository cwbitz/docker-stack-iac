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

- [ ] `make dry-run` on a host that already runs the pinned Docker exits 0; on a
      fresh host without Docker it fails with the explicit Docker-missing message
      pointing at the real deploy; the `CHANGE_ME_HOST_IP` placeholder is refused
      with `make prep` named.
- [ ] `make deploy` (its bootstrap step): `iac` created with passwordless sudo
      and the configured keys, Docker Engine and Compose v2 present; a second run
      changes nothing.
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
- [ ] The NetBox topology reconciler creates every declared site/device/VM/VLAN/
      prefix/IP/service on the first run, a second deploy reports no topology
      change, and `.config/netbox/topology.yml` (or `topology.yml.j2`) entries removed from the file
      disappear while manually created objects and extra tags survive.
- [ ] `media/books`, `media/audiobooks`, `media/podcasts` and `media/immich` are
      owned by `data_puid`/`data_pgid` (not `root`), and the book/audiobook apps
      write into them without a permission error.
- [ ] The EPG guide is fresh: `docker exec epg stat -c %y /epg/public/guide.xml`
      is within 48h, `docker exec epg sh -c "grep -c '<channel ' /epg/public/guide.xml"`
      is at least 75% of `inventory/host_vars/<host>/.config/epg/channels.yml`, no grab is stuck in
      `docker logs epg`, and the Dispatcharr `epg` source reports the same
      channel count.

### Observability, mesh and GPU

- [ ] Grafana loads its dashboards, Prometheus receives the pushed series
      (`source="agent"`), the declared registry targets are up (`source="scrape"`),
      Loki receives container logs and Tempo traces are queryable, all through Alloy.
- [ ] Adding a host's Alloy `prometheus.scrape` + `prometheus.remote_write` makes
      its series appear without changing the central config; the agent container is
      healthy and the peer is in its groups, and `scripts/apps/check-cadence.sh` reports every
      instance `ok` (a 15s stream; a slower one leaves its `rate()` panels empty).
- [ ] On a GPU host `scripts/apps/bench.sh` passes; on a host without one the
      playbook skips it, and `ALLOW_FAILURES=1` reports without failing.

### Backup and restore

- [ ] The daily `backup-staging.timer` + borg-ui plan produce an archive (check
      borg-ui → repository → archives) and the containers are running afterwards.
- [ ] Restore one named volume and one database from that archive; the app reads
      its old data and the rest of the stack is untouched.
- [ ] Restore GitLab with `ONLY=gitlab`; `make restore` restores `/etc/gitlab` and
      the GitLab backup, runs `gitlab-backup restore`, restarts and health-checks
      GitLab, and the restored projects/repositories are present without a manual
      follow-up command.
- [ ] `ONLY=<unknown>` fails before any restore action and lists the valid
      selectors.
- [ ] A truncated archive fails before stopping anything.

### Security surface

- [ ] `git ls-files` shows only `example/` under `inventory/host_vars`; `make lint`
      (gitleaks plus the privacy check) is green.
- [ ] Vault files on disk are `0600` and encrypted; `make view`/`edit`
      work per host and a no-op edit stays sorted. With a deploy writing to the
      vault while an editor is open, `make edit` refuses the save, leaves the
      deploy's keys in place and points at the kept edited text.
- [ ] sudoers: `iac` passwordless, `admin` password sudo, no stray entries.
- [ ] Host firewall is out of scope (host supply layer): apart from the opt-in
      `MACVLAN-ISOLATION` chain (`docker.macvlan_isolation`), the deploy creates no
      firewall rules; if the host-supply firewall is enabled, only the
      documented public ports are open and its rule set is unchanged by a re-run.
- [ ] sshd policy from the per-host `system.sshd` map (`permit_root_login`,
      `password_authentication`, `kbd_interactive_authentication`): with password
      auth off, password login is refused, keyed login works, a missing
      `iac`/`root` key blocks before the drop-in is written, and a broken
      verification rolls the config back.
- [ ] A `-vvv` run of the deploy shows no vault value; `docker inspect` shows
      Docker sockets restricted to the components that need them (read-only
      wherever only API reads are required) and no unnecessary published ports
      or capabilities.

### Contracts

- [ ] `AGENTS.md`, `docs/` and this runbook match observed behaviour; a
      contradiction is recorded as a defect.
