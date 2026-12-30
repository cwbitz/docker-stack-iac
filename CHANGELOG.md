# Changelog

## [2.2.0](https://github.com/cwbitz/docker-stack-iac/compare/v2.1.1...v2.2.0) (2026-12-30)


### Features

* **dev:** add GitLab admin/restore support and make Apprise config operator-managed ([#16](https://github.com/cwbitz/docker-stack-iac/issues/16)) ([b5bc734](https://github.com/cwbitz/docker-stack-iac/commit/b5bc7341d8ba6503ce10aea8bda40e1a0d505ab2))

## [2.1.1](https://github.com/cwbitz/docker-stack-iac/compare/v2.1.0...v2.1.1) (2026-12-26)


### Bug Fixes

* **bootstrap:** add admin as the last SSH bootstrap identity ([#14](https://github.com/cwbitz/docker-stack-iac/issues/14)) ([1bbd0f6](https://github.com/cwbitz/docker-stack-iac/commit/1bbd0f6029efd683f9c0dc65b5c175890a2e6897))

## [2.1.0](https://github.com/cwbitz/docker-stack-iac/compare/v2.0.1...v2.1.0) (2026-12-25)


### Features

* manage app credentials from the vault and standardize runtime configuration ([#12](https://github.com/cwbitz/docker-stack-iac/issues/12)) ([6b6095c](https://github.com/cwbitz/docker-stack-iac/commit/6b6095c3d452e9d08debca970754edc68a47fbdb))

## [2.0.1](https://github.com/cwbitz/docker-stack-iac/compare/v2.0.0...v2.0.1) (2026-12-23)


### Bug Fixes

* **bootstrap:** read admin username in public key specs ([#7](https://github.com/cwbitz/docker-stack-iac/issues/7)) ([b59f09c](https://github.com/cwbitz/docker-stack-iac/commit/b59f09c163c580472f1a4ff71f90affb0f7f478a))
* **db:** migrate the Postgres data directory safely ([#9](https://github.com/cwbitz/docker-stack-iac/issues/9)) ([7465703](https://github.com/cwbitz/docker-stack-iac/commit/74657038e569c827ac2690942b3c49a563639954))
* **netbox:** disable pooling so DB restarts recover cleanly ([#10](https://github.com/cwbitz/docker-stack-iac/issues/10)) ([31e5a9f](https://github.com/cwbitz/docker-stack-iac/commit/31e5a9fe561b32324b09119de4e428d85c17f966))
* **roles:** make dry-run check mode safe ([#8](https://github.com/cwbitz/docker-stack-iac/issues/8)) ([15cce40](https://github.com/cwbitz/docker-stack-iac/commit/15cce409502767d7adf4a0dcbd36e3608c881c30))

## [2.0.0](https://github.com/cwbitz/docker-stack-iac/compare/v1.0.2...v2.0.0) (2026-12-23)


### ⚠ BREAKING CHANGES

* **users:** migrate admin account schema and make bootstrap idempotent
* **config:** standardize project enable switches to enable

### Features

* **users:** migrate admin account schema and make bootstrap idempotent ([cddd5fe](https://github.com/cwbitz/docker-stack-iac/commit/cddd5fee984a5446e963bf76542696a223950fc7))


### Code Refactoring

* **config:** standardize project enable switches to enable ([72366c1](https://github.com/cwbitz/docker-stack-iac/commit/72366c1f431fa81880239ed87fd7b1bb82b24e3f))

## [1.0.2](https://github.com/cwbitz/docker-stack-iac/compare/v1.0.1...v1.0.2) (2026-12-23)


### Bug Fixes

* **db:** derive PGDATA from the PostgreSQL major version ([13b048f](https://github.com/cwbitz/docker-stack-iac/commit/13b048f2c2bad8cda4bb7c35afb389c12b6a72e3))
* **hms:** isolate downloaders on their pinned macvlan addresses ([cbf7514](https://github.com/cwbitz/docker-stack-iac/commit/cbf75146be2a34684e0d01d0987b64479b08b6f4))

## [1.0.1](https://github.com/cwbitz/docker-stack-iac/compare/v1.0.0...v1.0.1) (2026-12-23)


### Bug Fixes

* **backup:** avoid a literal boolean comparison in the OIDC guard ([3763fd0](https://github.com/cwbitz/docker-stack-iac/commit/3763fd06bdd4ea78009a22efd17414b9ffcd2d79))

## 1.0.0 (2026-12-23)


### ⚠ BREAKING CHANGES

* **vault:** rename user password keys to vault_user_*
* **make:** replace REBUILD=1 with FORCE=1 when deploying a rebuilt host.
* **iptv:** keep channel numbers stable across M3U refreshes
* **observability:** existing Snort3 dashboards, alert rules, monitors and notification topics are removed; deployments must point IDS forwarding at Suricata and reconfigure the ntfy topic.
* **apps:** apps.<role>.<app>.admin_username entries are replaced by apps.<role>.<app>.users.admin.name.
* **sshd:** sshd.hardening_enabled is removed; hosts opt into password login with sshd.password_authentication or kbd_interactive_authentication.
* **users:** host_vars must replace ssh_keys, admin_username, create_admin_user and data_user/data_puid/data_pgid with users.root/iac/admin.
* **mirrors:** host_vars must move docker_registry_mirrors and image_mirrors under mirrors.docker_registry / mirrors.github / mirrors.gitlab.
* **ssh:** host_vars must replace the flat key paths and host_admin_username with ssh_keys.<id>.{pubkey,privkey} and admin_username, and create_admin_account with create_admin_user.
* **dispatcharr:** sources.yml must declare providers instead of accounts.
* **iptv:** the provider input is metadata.yml, playlist-policy.yml uses country_lineups and country_category_lineups, generated playlists live under playlists/, and the base is playlist-full.yml.
* **infra:** make CrowdSec optional
* **config:** hand operator configuration to per-host .config fragments
* **infra:** TLS/ACME, the CrowdSec bouncer plugin, the metrics/API entrypoints and the access log must now be declared in `.config/traefik/`.
* **infra:** acquisition, profiles and the notification target must now be declared in `.config/crowdsec/`.
* **observability:** a host must now supply its Grafana provisioning files; the rendered datasources (uid `prometheus`/`loki`/`tempo`/`pyroscope`) and the ntfy contact points no longer appear without them.
* **observability:** a host that enabled a component without a `.config/<app>/` file now gets the container but no scrape job, retention or collection pipeline for it.
* **dev:** the two removed GitLab knobs are no longer read; set the footprint in `.config/gitlab/`.
* **productivity:** `apps.productivity.searxng.engines` is no longer read; select engines in `.config/searxng/`.
* **infra:** `apps.infra.traefik.dynamic_routers` is no longer read; declare routers under `.config/traefik/dynamic/`.
* **observability:** the four removed apps knobs are no longer read; declare the same intent in the per-host fragments instead.
* **hms:** the bindery_st component and its bindery-st compose project are gone; Storyteller instead mounts media/storyteller and downloads/storyteller. The existing bindery_st_data volume is left untouched for manual cleanup.
* **hms:** container paths changed (/media and /downloads are now /data/media and /data/downloads), the Calibre library moved from the calibre_web_automated_library volume to media/books, and the 4K libraries moved from media/4k to media/movies-4k and media/tvshows-4k. Existing hosts must follow the migration steps in docs/RUNBOOK.md before their stacks are started again.
* **mirrors:** operators carrying registry_mirror_gitlab in host_vars must rename it to gitlab_registry_mirror.
* **backup:** the borgmatic backup scheme and its operator knobs are gone; configure the borg-ui scheme (containers.backup.borgui) instead.
* **config:** move host knobs and shared pins out of group_vars
* **bootstrap:** rename the automation account from ansible to iac
* **config:** existing host_vars must drop the removed aliases and rename netbird_discovery_enabled, traefik_api_user and borgui_api_cron; SSH key paths, the admin account name, the SSO username and the contact emails are now read from main.yml, and the Cloudflare token is vault-only.
* **inventory:** rename the connection wiring and admin switch
* **productivity:** remove the opencloud component
* **inventory:** hosts must be added/migrated through the inventory and `host_vars/<host>/main.yml`; the removed vault keys no longer apply.
* **vault:** per-host vault keys were renamed and the two vault files were merged. Update inventory/host_vars/<host>/vault.yml: move vault_remnawave_api_token into vault.yml (vault_managed.yml is removed); rename vault_db_valkey_password -> vault_valkey_password, vault_observability_grafana_oauth_client_id/secret -> vault_grafana_oauth_client_id/secret, vault_borgmatic_ssh_private_key_file -> vault_borgmatic_ssh_privkey_file, vault_borgmatic_passphrase -> vault_borgmatic_repo_passphrase, vault_admin_email -> vault_acme_email + vault_app_admin_email; remove vault_become_password.
* **ssh:** the per-host vault connection-identity variables are renamed (vault_{ansible,admin,root}_* -> vault_host_{ansible,admin,root}_*); rename them before deploying.
* **backup:** named volumes are renamed and pinned; a host that already runs the former volume names must migrate the data before the next deploy uses the new names.

### Features

* **apps:** add per-container telemetry and update-check knobs ([d429916](https://github.com/cwbitz/docker-stack-iac/commit/d429916028b06d90dba81f60a8af148e9c67debe))
* **authentik:** extend the forward-auth session lifetime ([d13ace0](https://github.com/cwbitz/docker-stack-iac/commit/d13ace0705aeb30d4f463aadb875b28a974fcb61))
* **backup:** back up the homarr volume ([2a4c511](https://github.com/cwbitz/docker-stack-iac/commit/2a4c5114f3942a064af2a7506ac6ca7d7cf3a2f6))
* **backup:** drop the borgmatic scheme ([62a11e7](https://github.com/cwbitz/docker-stack-iac/commit/62a11e763d30c8069082adfba847fc0348835ba4))
* **backup:** publish how old the last borg-ui run is ([da44ac2](https://github.com/cwbitz/docker-stack-iac/commit/da44ac2c27536a90e2d4b7b1da44a84ea532393b))
* **bench:** add the IDS log backend benchmark harness ([0317def](https://github.com/cwbitz/docker-stack-iac/commit/0317def084ea767ba232c5adac0f7f4ba04c92ec))
* **bench:** add the OpenSearch benchmark tooling ([cad5d34](https://github.com/cwbitz/docker-stack-iac/commit/cad5d344d971df8ec9306661396318775b45f576))
* **calibre-web-automated:** seed default users and wait for first boot ([9f45b45](https://github.com/cwbitz/docker-stack-iac/commit/9f45b45c002d1380cbc4fca5f88804c4eb77ea1f))
* **config:** scope the containers map per host ([f93c8a3](https://github.com/cwbitz/docker-stack-iac/commit/f93c8a345cee874dc0dbf2b65d64f44addc30eae))
* **config:** validate operator knobs against a committed schema ([ad2581e](https://github.com/cwbitz/docker-stack-iac/commit/ad2581ed59c64e56ff73dae9e752446531779dad))
* **dev:** add it-tools ([afa939e](https://github.com/cwbitz/docker-stack-iac/commit/afa939e76c99524e3be602b81e5420a2b870b918))
* **dev:** add Shumoku topology visualization ([d08d97b](https://github.com/cwbitz/docker-stack-iac/commit/d08d97b08b1bbbd955b16390bd3bc39db97afeb2))
* **dispatcharr:** attach alternate streams from backup sources ([2586bb6](https://github.com/cwbitz/docker-stack-iac/commit/2586bb67a7042ebd82419f7f043430a15695485d))
* **dispatcharr:** match the EPG by exact tvg_id ([2c4a6f4](https://github.com/cwbitz/docker-stack-iac/commit/2c4a6f4f906dd2c1291333276935613ec1e72abe))
* **dispatcharr:** pin a provider's channels to one stream profile ([2ed0b82](https://github.com/cwbitz/docker-stack-iac/commit/2ed0b82bbfbae83ca30b69803f14261e08e1d8d5))
* **dispatcharr:** select a stream profile for the whole channel chain ([3c25a27](https://github.com/cwbitz/docker-stack-iac/commit/3c25a2720d9e1966666ccb75720def491b5534d5))
* **dispatcharr:** serve the outputs with the stable tvg_id ([6cfd5a5](https://github.com/cwbitz/docker-stack-iac/commit/6cfd5a5a6faba0601e0e4326dbb420f72ac37f52))
* **dispatcharr:** support filtered providers and shared profiles ([faf53d2](https://github.com/cwbitz/docker-stack-iac/commit/faf53d2b76c5d3d6b27d523d15d47ccefc621dce))
* **dispatcharr:** warm the EPG cache before the channel sync ([b84f4a7](https://github.com/cwbitz/docker-stack-iac/commit/b84f4a7d718d3f9f458fe6b9f119d4b4057504de))
* **docker:** install and pin Docker CE and restart socket consumers ([8b00610](https://github.com/cwbitz/docker-stack-iac/commit/8b006109bfa841925aa7bcfc4b89029b256eb685))
* **docker:** support a mirror override for the Docker CE repository ([67abd0f](https://github.com/cwbitz/docker-stack-iac/commit/67abd0f98d4ea628467d672f44aeeb048ad225df))
* **epg:** fail the deploy when the guide is stale or unsupported ([40e181a](https://github.com/cwbitz/docker-stack-iac/commit/40e181a50959a202098874d46633de6366a1dbc4))
* **epg:** let epg_janitor own guide matching ([c8412a2](https://github.com/cwbitz/docker-stack-iac/commit/c8412a224fd3ac2544d3946fd81b4da5fbacd658))
* **epg:** make epg_janitor the sole matcher and dedupe guides ([a8b029f](https://github.com/cwbitz/docker-stack-iac/commit/a8b029f3c68319f17e85414fc3c654e4f5a079f2))
* **epg:** serve a filler programme for guide-less channels ([d2da84f](https://github.com/cwbitz/docker-stack-iac/commit/d2da84f9997794e9254b70781e65ade204888352))
* **gpu-bench:** exercise whisper.cpp CUDA on subgen ([f290551](https://github.com/cwbitz/docker-stack-iac/commit/f290551ec22804cfe566ab478f3567ff5a84f872))
* **helpers:** let a fragment replace a base list entry by key ([0a1d69c](https://github.com/cwbitz/docker-stack-iac/commit/0a1d69c23dbcc2386d3fd6f3a78e658202d11ba5))
* **helpers:** remove labeled containers during stack teardown ([5d646e3](https://github.com/cwbitz/docker-stack-iac/commit/5d646e3fb9fa7f8c7bc607dfb4123cdaab3a97fe))
* **helpers:** render a required-minimum config plus per-host fragments ([ae9fd83](https://github.com/cwbitz/docker-stack-iac/commit/ae9fd83d7ab608da627d004a53823f7e810da780))
* **hms:** add kapowarr comic manager ([0bf98c0](https://github.com/cwbitz/docker-stack-iac/commit/0bf98c08c2d913ed3ccefc6622f0dfa7830d2782))
* **hms:** adopt app-generated API keys into the vault ([e0e0152](https://github.com/cwbitz/docker-stack-iac/commit/e0e0152626111743b2072d482f94b56d774abcc6))
* **hms:** attach declared fallback streams to Dispatcharr channels ([80bffca](https://github.com/cwbitz/docker-stack-iac/commit/80bffca9cd6e61a6289000a4573e69a05a080ae1))
* **hms:** bridge IPTV streams through nginx and FlareSolverr ([5e9d7ab](https://github.com/cwbitz/docker-stack-iac/commit/5e9d7aba07e92e317be188e1f9cc166beab6e3f2))
* **hms:** drive Dispatcharr and EPG through the panel API ([a37f373](https://github.com/cwbitz/docker-stack-iac/commit/a37f373c5e42fc9d996a80684cca135cbd4f69f9))
* **hms:** enforce the Servarr Forms login and inject API keys ([4facf73](https://github.com/cwbitz/docker-stack-iac/commit/4facf7345d69c90e59909832786c6a53c1d6131e))
* **hms:** give calibre-web-automated a persisted ingest folder ([544d8d7](https://github.com/cwbitz/docker-stack-iac/commit/544d8d7351ef2f3ff27cb0b4f12efcbef3268a62))
* **hms:** isolate the downloaders from the internal bridges ([5351d1e](https://github.com/cwbitz/docker-stack-iac/commit/5351d1ef9ff4abbac809f65815f993b7390c8758))
* **hms:** keep the Dispatcharr proxy health timings in the deploy ([29c299d](https://github.com/cwbitz/docker-stack-iac/commit/29c299dc124784ebba1b2702d3e156f48501af1d))
* **hms:** limit the fallback streams attached per channel ([dcbc26d](https://github.com/cwbitz/docker-stack-iac/commit/dcbc26d195f3926b2dd9c54d1c24dd7cea14cd77))
* **hms:** manage Jellyfin transcoding and its admin API key ([5cce8f0](https://github.com/cwbitz/docker-stack-iac/commit/5cce8f0c546d16408dc74e2ec72c46ba7aff9db3))
* **hms:** manage the qBittorrent WebUI password in the vault ([c82a1a8](https://github.com/cwbitz/docker-stack-iac/commit/c82a1a8d0c66a65007364f2d60f9becd7fdaa71b))
* **hms:** pin the downloaders to macvlan and provision the slate plugin ([4e9ba60](https://github.com/cwbitz/docker-stack-iac/commit/4e9ba60d5bb5fb1eb2f0ac524942f7781e3b852e))
* **hms:** place the downloaders on a separate macvlan segment ([e36b54a](https://github.com/cwbitz/docker-stack-iac/commit/e36b54a466c4a93845a380eb1ea9fe6cd2542702))
* **hms:** refresh the provider data from the managed host ([953b2c0](https://github.com/cwbitz/docker-stack-iac/commit/953b2c00d12a64ef50ea2ae55deb6e8b0c3c127f))
* **hms:** route qbittorrent egress through its macvlan address ([b0f5475](https://github.com/cwbitz/docker-stack-iac/commit/b0f54754a093f2103935f06a70d56dd9b51cbc92))
* **hms:** serve the media tree from one shared data mount ([42ea558](https://github.com/cwbitz/docker-stack-iac/commit/42ea558f181159f0e4899a3dad63d5a372ad7ab3))
* **hms:** sync Recyclarr from the TRaSH guides ([b12cff9](https://github.com/cwbitz/docker-stack-iac/commit/b12cff9fdbe30f2a40d0ca47740f9979c564f8dc))
* **hms:** uninstall retired Dispatcharr plugins ([2b02c79](https://github.com/cwbitz/docker-stack-iac/commit/2b02c79a3dfb090169b6c2510f0f05dd69d318ec))
* **honk:** generate the IPTV routing fragments from the provider metadata ([48e37cd](https://github.com/cwbitz/docker-stack-iac/commit/48e37cdd97055b7c4e0b353a7d88923eb643e96e))
* **host-init:** scaffold main.yml without blank lines ([a4aeb4c](https://github.com/cwbitz/docker-stack-iac/commit/a4aeb4c98b6cb4f06172624bfc13ea472ff3f063))
* **infra:** add the CrowdSec web UI and blocklist importer ([1b1799e](https://github.com/cwbitz/docker-stack-iac/commit/1b1799e50a08da78d9e5b9c0b10c441819a0aed4))
* **infra:** add the Homarr dashboard ([071c2fa](https://github.com/cwbitz/docker-stack-iac/commit/071c2fa0a3e8bf35e1aaddbb410b98c592db023a))
* **infra:** export Traefik OTLP traces to the observability stack ([9b5f026](https://github.com/cwbitz/docker-stack-iac/commit/9b5f026c9957a374103cb4853de787618651bf79))
* **infra:** expose Traefik's API to in-cluster tools with basic auth ([8ce10b9](https://github.com/cwbitz/docker-stack-iac/commit/8ce10b957ca4b5b4359b68341ae810aabc537bb2))
* **infra:** make CrowdSec optional ([fb1bf00](https://github.com/cwbitz/docker-stack-iac/commit/fb1bf000a93463f2db58f869364a49efaabb18b4))
* **infra:** provision the initial Remnawave subscription user ([86ee60d](https://github.com/cwbitz/docker-stack-iac/commit/86ee60dc65b25507723c47dfc721c315b2086070))
* **infra:** push crowdsec bans to ntfy ([ea89cfe](https://github.com/cwbitz/docker-stack-iac/commit/ea89cfe4d5ba89ca3382f2c0e73c34ed36c682e4))
* **iptv:** add operator stream overrides to the playlist generator ([04c1196](https://github.com/cwbitz/docker-stack-iac/commit/04c119626648242953a33e2a75d971dcab8db706))
* **iptv:** allow a per-channel country override ([9cdecd2](https://github.com/cwbitz/docker-stack-iac/commit/9cdecd2f563223770d9e13fef53bef3c40598677))
* **iptv:** apply stream overrides during the host refresh ([9510364](https://github.com/cwbitz/docker-stack-iac/commit/95103647a3e56c452256188564d82bb72d0ae69a))
* **iptv:** build one metadata entry per channel feed ([cc4db31](https://github.com/cwbitz/docker-stack-iac/commit/cc4db319f0475a12d87f0153af929141cb23ed5c))
* **iptv:** derive country, language and usable lineups ([a0d27c0](https://github.com/cwbitz/docker-stack-iac/commit/a0d27c0244d12effeb873af402785944764fe124))
* **iptv:** derive selectable lineups from metadata ([3f8c9b1](https://github.com/cwbitz/docker-stack-iac/commit/3f8c9b188f313804e590952f75ccfa01ca4b8f40))
* **iptv:** fail over live streams without decodable media ([9d62acc](https://github.com/cwbitz/docker-stack-iac/commit/9d62acc634e1542c2c42bc85e625b62fdf988b61))
* **iptv:** generate playlist data outside host_vars and route guide sites ([d69a271](https://github.com/cwbitz/docker-stack-iac/commit/d69a271c1bdecc95d2ca7cec1fb5a409015d0a95))
* **iptv:** handle streams the proxy cannot play ([77af639](https://github.com/cwbitz/docker-stack-iac/commit/77af6396590cf9b1ab830440e55503ebe3ec064b))
* **iptv:** import the provider URL and manage channel state in the panel ([e177cc0](https://github.com/cwbitz/docker-stack-iac/commit/e177cc0572ef76dda0a0a42ad50cd60310e4d844))
* **iptv:** keep channel numbers stable across M3U refreshes ([3e7d4ea](https://github.com/cwbitz/docker-stack-iac/commit/3e7d4eaf1c186baad81716b2452d78aaf61df99f))
* **iptv:** make the CC&gt; prefix the default channel-name format ([a9d3460](https://github.com/cwbitz/docker-stack-iac/commit/a9d3460712d30126c2c61bf191b4a7a2ce0ab756))
* **iptv:** manage the stream override lifecycle ([9e641f9](https://github.com/cwbitz/docker-stack-iac/commit/9e641f91c743621c8ff6fdab6cbf85e3fde5f9ed))
* **iptv:** pass an EPG site allowlist through the metadata refresh ([9d97917](https://github.com/cwbitz/docker-stack-iac/commit/9d9791726e3331540ba6f153726b678e4a4353fe))
* **iptv:** pin operator streams for channels the catalog cannot serve ([d675aaf](https://github.com/cwbitz/docker-stack-iac/commit/d675aaf0639bf1f04b1395a6251589cbf9e47f31))
* **iptv:** prune dead channels from checker results ([d873fde](https://github.com/cwbitz/docker-stack-iac/commit/d873fde568d50704abf8d17b1f2d8cc361fff7af))
* **iptv:** rebuild the provider pipeline and stream resolver ([6894c71](https://github.com/cwbitz/docker-stack-iac/commit/6894c718e6d6713055f869231794fb81b0bab841))
* **iptv:** replay a finite VOD source with an ffmpeg-loop delegate ([7adce49](https://github.com/cwbitz/docker-stack-iac/commit/7adce49dbe865f5cbd3ce6e5971eef2e93234ad4))
* **iptv:** route cross-region stream hosts to one shared group ([16f1da0](https://github.com/cwbitz/docker-stack-iac/commit/16f1da0751b8c9bc8d3425ccb5f69c3dd8ff5190))
* **iptv:** sort numbered channel series naturally ([40ba9e1](https://github.com/cwbitz/docker-stack-iac/commit/40ba9e1bfa086b63ab3e205bd9ee7d158d0c7f7d))
* **iptv:** split routing fragments into major and minor chunks ([7de9f03](https://github.com/cwbitz/docker-stack-iac/commit/7de9f03e0bad66df021aeca4e343f6798d8f0212))
* **lint:** reject real identifiers in tracked files ([051328c](https://github.com/cwbitz/docker-stack-iac/commit/051328cb5330abb832aba89698f3bc0d812b8092))
* **list:** print the container name and tidy the inventory footer ([f2aff79](https://github.com/cwbitz/docker-stack-iac/commit/f2aff79b905bde205fe75a2a52e599785bf6e3e2))
* **list:** show the backup role, mark descriptive usernames, gate on running containers ([4b4895f](https://github.com/cwbitz/docker-stack-iac/commit/4b4895fce78e9a3a78ed695c3036b9b7c9d9ff70))
* **make:** add a rebuilt-host reset switch ([e2663c3](https://github.com/cwbitz/docker-stack-iac/commit/e2663c3708d41c14347b1211277455b2441b4537))
* **make:** prune host-returned vault secrets on REBUILD=1 ([2a2c366](https://github.com/cwbitz/docker-stack-iac/commit/2a2c3666f303f5a042c4702b32434e38e477a856))
* **make:** reject unsupported command-line variables ([1f26b27](https://github.com/cwbitz/docker-stack-iac/commit/1f26b274852ab7cd03cc9c252a52146078bb3123))
* **make:** scaffold the inventory, host config and vault in host-init ([e649d7b](https://github.com/cwbitz/docker-stack-iac/commit/e649d7bf4735fa464c984329fc6028b8b385e3ed))
* **make:** target deploy hosts from the inventory ([ad5bf36](https://github.com/cwbitz/docker-stack-iac/commit/ad5bf3607a4e40c942ddf849e3f0950106a5ea02))
* **mdd-sim-gateway:** validate the usb_devices knob ([9db13a4](https://github.com/cwbitz/docker-stack-iac/commit/9db13a4165547c04facd1ee7146812059c05142e))
* **mirrors:** group the mirror knobs and bootstrap the APT mirror ([e0e6776](https://github.com/cwbitz/docker-stack-iac/commit/e0e6776e9bbee1db384db966a442f856dc157621))
* **monitoring:** converge the disabled slice off ([3eef94a](https://github.com/cwbitz/docker-stack-iac/commit/3eef94a4046e5da997833498ede106e9e4099d53))
* **monitoring:** deploy the host node_exporter ([08a3350](https://github.com/cwbitz/docker-stack-iac/commit/08a335021c01ae9d740597d7c6f1d5f7fcf18c4e))
* **netbird:** add the .config/netbird example ([5a786a6](https://github.com/cwbitz/docker-stack-iac/commit/5a786a6177103fe801b936e3a21db3994a67a830))
* **netbird:** let the agent manage the host DNS resolver ([85549c4](https://github.com/cwbitz/docker-stack-iac/commit/85549c4dfdd71bc017bc264bd4b3d9eececf1292))
* **netbird:** restart a dead overlay agent after the deploy ([b3dc7e3](https://github.com/cwbitz/docker-stack-iac/commit/b3dc7e36c5e37cf3b0048339571fed97a1ad6d40))
* **netbox:** reconcile locations, device clusters and VLAN resets ([f27920e](https://github.com/cwbitz/docker-stack-iac/commit/f27920e305e4f855d3297ef4dba597f64726e02a))
* **netbox:** reconcile the declared topology ([7067e19](https://github.com/cwbitz/docker-stack-iac/commit/7067e196adedb62023ba835a276cdcb497c147b5))
* **netbox:** reconcile the desired topology through the API ([9d974c4](https://github.com/cwbitz/docker-stack-iac/commit/9d974c464c967497bce88a64352063e89f6ea163))
* **observability:** add a publish_addr knob for Prometheus ([5873308](https://github.com/cwbitz/docker-stack-iac/commit/5873308f00b9301f1f33277890cd8f261b97a8a4))
* **observability:** add Grafana API and Prometheus prune playbooks ([1744c10](https://github.com/cwbitz/docker-stack-iac/commit/1744c10cd59005075f5f5ed313350edee642d949))
* **observability:** add the OpenSearch and Suricata log stack ([0c88122](https://github.com/cwbitz/docker-stack-iac/commit/0c88122cb94962016ae4ca1ce4aedaf13721149e))
* **observability:** add the optional ElastiFlow flow collector ([d97fc73](https://github.com/cwbitz/docker-stack-iac/commit/d97fc73cfb867b5772e51b864f12b72a63c7ce61))
* **observability:** alert on Snort rule update health ([60469b8](https://github.com/cwbitz/docker-stack-iac/commit/60469b80d1d53328eb1455521c3f01fcc87cce7d))
* **observability:** alert on the IDS layer ([3903362](https://github.com/cwbitz/docker-stack-iac/commit/3903362a567df1bb351a092e5293d9f0635741fb))
* **observability:** check the cadence of pushed series ([2765b8d](https://github.com/cwbitz/docker-stack-iac/commit/2765b8d7584e4d85586175617915e2e49b340c6f))
* **observability:** collect container metrics with cAdvisor ([a50f554](https://github.com/cwbitz/docker-stack-iac/commit/a50f554dce5e7f3886dbb57d92bf5f9a944e9441))
* **observability:** correlate the ids metrics source ([ca2ecfd](https://github.com/cwbitz/docker-stack-iac/commit/ca2ecfdf0af3e2c633d029c1131832cff27689a4))
* **observability:** darken the hovered country on the IDS map ([7192fb5](https://github.com/cwbitz/docker-stack-iac/commit/7192fb532b82b97e745c84976744a294db366be1))
* **observability:** discover NetBird peers and refresh the dashboards ([b1f116a](https://github.com/cwbitz/docker-stack-iac/commit/b1f116a5f49b4cb13a3c735964e5351cb866c2d5))
* **observability:** draw the IDS map from a bundled country atlas ([be9e775](https://github.com/cwbitz/docker-stack-iac/commit/be9e775419f68c1937f66e4fb86184cf5ae41fd9))
* **observability:** fold the NetBird machine and access views into one dashboard ([3f45fdd](https://github.com/cwbitz/docker-stack-iac/commit/3f45fdd2f71e918f220ca016b76ec87ec2b98356))
* **observability:** format Grafana alerts on the ntfy side ([6721a61](https://github.com/cwbitz/docker-stack-iac/commit/6721a61846e1f36aae5d9b1efc3c34eea5e2a560))
* **observability:** make the Snort3 dashboard refresh interval configurable ([a023f52](https://github.com/cwbitz/docker-stack-iac/commit/a023f526742c4a5228ac56a4bfacd1400455836c))
* **observability:** probe the NetBird API so the target tracks server liveness ([31661dd](https://github.com/cwbitz/docker-stack-iac/commit/31661ddf98d97413206afa0c32a37c40492d7903))
* **observability:** provision dashboards, mesh discovery, alerting and OTLP ingest ([fd1750e](https://github.com/cwbitz/docker-stack-iac/commit/fd1750e05d303c2815a169a4e5e2c73a934e7e4a))
* **observability:** provision dashboards, remote CrowdSec metrics and Loki publish ([a9d2791](https://github.com/cwbitz/docker-stack-iac/commit/a9d2791b9169f08f2354e601228b045eea6c28a2))
* **observability:** provision the ntfy alerting policy separately ([bfe32b9](https://github.com/cwbitz/docker-stack-iac/commit/bfe32b9459aedb257f3ad89d2ceb25098de1ce05))
* **observability:** quantize the IDS map shading ([52b07c1](https://github.com/cwbitz/docker-stack-iac/commit/52b07c1266174d27683c8f2f2a21c988bec1848c))
* **observability:** rebuild the metric pipelines and dashboards ([a5901e7](https://github.com/cwbitz/docker-stack-iac/commit/a5901e7a9f5e274511ca7c6efa485d5b38f66b96))
* **observability:** receive remote telemetry and correlate metrics to logs ([b6acde4](https://github.com/cwbitz/docker-stack-iac/commit/b6acde49e5d7b103cbb5e7d4c273227cfa1c1cbf))
* **observability:** replace Snort3 with Suricata in the IDS log stack ([e9d61e7](https://github.com/cwbitz/docker-stack-iac/commit/e9d61e74356a2166ba746b44b9c2fd68dbb6c2fb))
* **observability:** rework the OpenSearch stack and IDS dashboards ([051e40f](https://github.com/cwbitz/docker-stack-iac/commit/051e40fb976bdf59f1994a5a4ebc585811b0bab0))
* **observability:** route alerts by severity with a quiet heartbeat ([74b68f1](https://github.com/cwbitz/docker-stack-iac/commit/74b68f1163ea66ee3cf211dedea51c0b5fb0ae56))
* **observability:** tag the NetBird exporter tasks ([7b003c8](https://github.com/cwbitz/docker-stack-iac/commit/7b003c844cf2f2427c062b0ae0ce844050d6afa6))
* **productivity:** add Collabora and Apprise, and converge Nextcloud ([b1f8011](https://github.com/cwbitz/docker-stack-iac/commit/b1f8011ea73fc8f5546bbbae36aeff1f143c741f))
* **productivity:** gate MDD Sim Gateway on USB device presence ([6cf4697](https://github.com/cwbitz/docker-stack-iac/commit/6cf46975d41ae2f5fd7dceaebb39d922b3c7dd09))
* **productivity:** generate and route the Sub-Store backend path ([f751add](https://github.com/cwbitz/docker-stack-iac/commit/f751addbb58a8ae6155c48e5c59b60875d627b14))
* **productivity:** tune ntfy, SearXNG and Obsidian ([211c162](https://github.com/cwbitz/docker-stack-iac/commit/211c1629b7182ec746079a7f9c4b9e351f7fc80b))
* **recyclarr:** run the sync server from rendered settings ([07b5d4e](https://github.com/cwbitz/docker-stack-iac/commit/07b5d4e7bb53625d36c75a47ad514f986c61c0ff))
* **remnawave:** declare the proxy topology, squads and subscribers ([bece407](https://github.com/cwbitz/docker-stack-iac/commit/bece407da4af230e25ae5d5818fca82b22d2dfce))
* **remnawave:** generate REALITY shortIds and advertise HY2 port hopping ([5086c98](https://github.com/cwbitz/docker-stack-iac/commit/5086c987ea81ff0f4efc9916293e1abf14ddfa94))
* **shumoku:** manage topology display and source options per host ([2dae6eb](https://github.com/cwbitz/docker-stack-iac/commit/2dae6eb3c3a44063c874d29e61cc5445ccaad889))
* **sshd:** manage SSH hardening from per-host settings ([0f367a5](https://github.com/cwbitz/docker-stack-iac/commit/0f367a5ce2f6bd09c20701372004c8afe65c6263))
* **sshd:** opt-in key-only SSH hardening ([b5d8fe6](https://github.com/cwbitz/docker-stack-iac/commit/b5d8fe67060c1c723716be10d5b8addb2fc3d25e))
* **ssh:** enforce host-key verification ([d82cf8c](https://github.com/cwbitz/docker-stack-iac/commit/d82cf8c005bf84da26d3c1350a0e1ecebfa3ca28))
* **sso:** add native OIDC integrations ([d276656](https://github.com/cwbitz/docker-stack-iac/commit/d276656c7b545f3b40d4a3c699479e75be826bb8))
* **traefik:** enable the hybrid PQ key exchange ([c5e172b](https://github.com/cwbitz/docker-stack-iac/commit/c5e172b9044fa045cf7ff900cde5d4ee256677ae))
* **traefik:** expose the dynamic middleware and TLS policy as fragments ([5c759dd](https://github.com/cwbitz/docker-stack-iac/commit/5c759dda9684cb4498f5ab69ffc4548d314aba39))
* **traefik:** redirect plain HTTP to HTTPS ([e772e92](https://github.com/cwbitz/docker-stack-iac/commit/e772e9221a41c81ce0407280cf794de7fc40f4f1))
* **users:** manage host identities and always provision admin ([efeea05](https://github.com/cwbitz/docker-stack-iac/commit/efeea05a9458bfa8a6d0678606c3f581f65edc67))
* **vault:** keep the key order alphabetical after an edit ([c42f20f](https://github.com/cwbitz/docker-stack-iac/commit/c42f20fa8ea8c7bf8301e895e44579c89c853df2))
* **vault:** rotate project-generated vault secrets ([e33b16e](https://github.com/cwbitz/docker-stack-iac/commit/e33b16eb11114e3b032c7285340f4b1a502061ce))
* **vaultwarden:** configure from the environment and wire Authentik SSO ([14b8612](https://github.com/cwbitz/docker-stack-iac/commit/14b86129e54745cbd6a551a450eb278f128e78ed))


### Bug Fixes

* **apt:** wait for the package-manager lock ([ae88815](https://github.com/cwbitz/docker-stack-iac/commit/ae88815e688181407e25f17f6fcdc294fa535904))
* **arcane:** update the v3 environment names ([bf6748a](https://github.com/cwbitz/docker-stack-iac/commit/bf6748a42852bb8cd0f3f82c35f906319f4b0d03))
* **audiobookshelf:** treat a missing OIDC subfolder default as empty ([de429e8](https://github.com/cwbitz/docker-stack-iac/commit/de429e8b2ea4f993be5c067a7367368a6cc70976))
* **authentik:** address the intended SSO app, group and binding in the API calls ([9275a1d](https://github.com/cwbitz/docker-stack-iac/commit/9275a1df9a21dbbf746f3f8c96eb88e25effe991))
* **authentik:** gate SSO applications on their container ([1443d01](https://github.com/cwbitz/docker-stack-iac/commit/1443d01902fc9998dbee1971f60c64f3dbac15fd))
* **backup:** accept the initial borg-ui admin password change ([04dd272](https://github.com/cwbitz/docker-stack-iac/commit/04dd2722979f909c24c53d11f4991c8f291c98f8))
* **backup:** push borgmatic logs to Loki only when Loki is enabled ([95a1ae5](https://github.com/cwbitz/docker-stack-iac/commit/95a1ae59ae24043fc74c9393d412127919813e02))
* **backup:** register borgui_api_run_after_configure in the knob schema ([fc0db8a](https://github.com/cwbitz/docker-stack-iac/commit/fc0db8a61403aa0d79438a0988abf8a23fd3b42c))
* **backup:** restore the canonical backup_named_volumes list ([269b469](https://github.com/cwbitz/docker-stack-iac/commit/269b4694a47b8796c4c95811a308c1bd37a65bd6))
* **backup:** stage fresh artifacts before the validation run ([b13fc7e](https://github.com/cwbitz/docker-stack-iac/commit/b13fc7ed7540617e9de0758a30d7d3d448e18bb3))
* **bench:** fail when a GPU path is unavailable instead of swallowing it ([ab5f546](https://github.com/cwbitz/docker-stack-iac/commit/ab5f5460a2e45f4021cf53242e621894d853170a))
* **bench:** use an example.com mailbox in the placeholder addresses ([2ac43e4](https://github.com/cwbitz/docker-stack-iac/commit/2ac43e41256ca062d5a79779c819bf474bffd2f8))
* **bootstrap:** ensure sudo and prove escalation in the identity probe ([fa84f7c](https://github.com/cwbitz/docker-stack-iac/commit/fa84f7c412f56fd4543f032e0bd929488f763a05))
* **bootstrap:** fall back to literal account names for the connection identities ([d42883f](https://github.com/cwbitz/docker-stack-iac/commit/d42883fee42fe279b4d3cb3db609664fb591a1dc))
* **bootstrap:** keep probe credentials off the process environment ([ef83349](https://github.com/cwbitz/docker-stack-iac/commit/ef833494ecacce2fda8ad01a403c782c801519cb))
* **bootstrap:** limit probe identities and fail on host key mismatch ([217659c](https://github.com/cwbitz/docker-stack-iac/commit/217659c1357d4c20fa0197c226bd119bbf8cc00b))
* **bootstrap:** map an unresolvable hostname to the loopback alias ([83e2326](https://github.com/cwbitz/docker-stack-iac/commit/83e2326aabc9e2bc9e9fa383ab7b482d4589c357))
* **bootstrap:** prefer key auth and bound each probe attempt ([029c251](https://github.com/cwbitz/docker-stack-iac/commit/029c25168325974ae081182f48071787da04f818))
* **bootstrap:** reject an empty probe identity ([7b73887](https://github.com/cwbitz/docker-stack-iac/commit/7b73887a7e1381fe21d00120ae39b7bc18f44a66))
* **bootstrap:** verify password-sudo escalation ([451a193](https://github.com/cwbitz/docker-stack-iac/commit/451a193c7d99cfaeadc0672ae1f6e2cf91604172))
* **borgui:** skip repository and plan lookups in check mode ([2d16ac7](https://github.com/cwbitz/docker-stack-iac/commit/2d16ac7a2ab4d6dfe63d627eddc6661d432cb80d))
* **config:** default the optional per-host knobs in the roles ([936b2dd](https://github.com/cwbitz/docker-stack-iac/commit/936b2dd888ee47457676efbb5c50fad307542cd3))
* **crowdsec:** map unmatched OIDC users to read-only role ([e13a45d](https://github.com/cwbitz/docker-stack-iac/commit/e13a45dd9e7a4fb7b7c779db5cf26e4c16dbfe43))
* **crowdsec:** reconcile the bouncer key and restart stale LAPI sessions ([695b2ae](https://github.com/cwbitz/docker-stack-iac/commit/695b2ae1627792d88cb5471334ad220bb2103ba3))
* **crowdsec:** restart containers started before the LAPI came up ([65b403a](https://github.com/cwbitz/docker-stack-iac/commit/65b403a58908ee239ed76c89f10770cecddc56b8))
* **crowdsec:** validate the web UI machine passwords before deploying ([bc4aaf6](https://github.com/cwbitz/docker-stack-iac/commit/bc4aaf6851cea9782180f648f9aad895f4d181e6))
* **deps:** consume and track the shared version pins ([93d1e4d](https://github.com/cwbitz/docker-stack-iac/commit/93d1e4d3156be9f6982b1daf3831f455c5215391))
* **deps:** point collabora at an existing image tag ([d3d7c36](https://github.com/cwbitz/docker-stack-iac/commit/d3d7c36b23bfdca240029f88ba050d6af25f3265))
* **dispatcharr:** attach backups to channels without a tvg-id ([8b9094f](https://github.com/cwbitz/docker-stack-iac/commit/8b9094f10dd199135bab249ad62a069398446166))
* **dispatcharr:** converge channels, streams and account provisioning ([2cc7b13](https://github.com/cwbitz/docker-stack-iac/commit/2cc7b1350ad9cb4a9100b2f4c11b3e0a182af463))
* **dispatcharr:** create XC users missing from the panel ([97ca7ea](https://github.com/cwbitz/docker-stack-iac/commit/97ca7ea3787994f0fe128956993cd1dad17eef8c))
* **dispatcharr:** deploy nginx-iptv under the dispatcharr tag ([60cdf19](https://github.com/cwbitz/docker-stack-iac/commit/60cdf192e0d922a70dcdf0d1a19ee5debbd712fb))
* **dispatcharr:** fail DRM and stalled streams over to the slate ([b131c06](https://github.com/cwbitz/docker-stack-iac/commit/b131c0623ce145c7189ce35f25d2f7158f0d4276))
* **dispatcharr:** fail over to the slate within the client timeout ([e1d9ea6](https://github.com/cwbitz/docker-stack-iac/commit/e1d9ea68a6b39b3b6094e89806921af8908b17ab))
* **dispatcharr:** keep the websocket on the container's own proxy ([bf3876f](https://github.com/cwbitz/docker-stack-iac/commit/bf3876f4304b52cae97b0b2c989c15312566487d))
* **dispatcharr:** prune empty channel groups left by removed providers ([2bc9cbf](https://github.com/cwbitz/docker-stack-iac/commit/2bc9cbf58ce80164ee717251119c22ac63a56fc4))
* **dispatcharr:** prune stale provider playlists ([c7f408a](https://github.com/cwbitz/docker-stack-iac/commit/c7f408a2c0f9abd5c3731a7f73eb6959815fb52c))
* **dispatcharr:** rebuild only the managed channel profiles ([0f5b73b](https://github.com/cwbitz/docker-stack-iac/commit/0f5b73b8e74a0594b1b97660e04d93243db884fb))
* **dispatcharr:** reconcile the installed plugin set from install_plugins ([17c03ae](https://github.com/cwbitz/docker-stack-iac/commit/17c03aebdf56aac6a32851da3af6a3b388e01dd1))
* **dispatcharr:** route the websocket to the asgi port ([c615ff8](https://github.com/cwbitz/docker-stack-iac/commit/c615ff8f3e6bca5fb24e4f8bd4d40568db1589d4))
* **dispatcharr:** skip unreachable backup stream sources ([1b9ff8d](https://github.com/cwbitz/docker-stack-iac/commit/1b9ff8d588aca63e2e7da20b7511e07262e6a7da))
* **dispatcharr:** source plugin release pins from role vars ([eb03a78](https://github.com/cwbitz/docker-stack-iac/commit/eb03a7842b7a24fa46883bd6096061277da83d3d))
* **dispatcharr:** start the offline slate and keep it last ([39c5c58](https://github.com/cwbitz/docker-stack-iac/commit/39c5c5899af98ca310ac0dbff4c9e0030f7ed0fa))
* **dispatcharr:** wait for plugin installs and tolerate timeouts ([dec92be](https://github.com/cwbitz/docker-stack-iac/commit/dec92be29e6c7ebca2aaa41087eff088c5eff995))
* **dispatcharr:** wait for the plugin registry and acknowledge declared capabilities ([0f92c16](https://github.com/cwbitz/docker-stack-iac/commit/0f92c16d80c7a757a8f2b7fd3419154d5ba05249))
* **epg:** strip invalid XML entities from the guide ([58708d8](https://github.com/cwbitz/docker-stack-iac/commit/58708d810aa19262be692d3dd0f232cb6fd432b0))
* **epg:** write channels.xml in place and sync it after import ([22eeaa7](https://github.com/cwbitz/docker-stack-iac/commit/22eeaa7038b23646ac262f6e3f26887f4c90cba8))
* **esim-gateway:** recommend the SIM-sized reader, not the full-size one ([836c80b](https://github.com/cwbitz/docker-stack-iac/commit/836c80bc06600bea7c19c57680d4ee91aec99840))
* give the throwaway staging and certbot containers stable names ([ad009f2](https://github.com/cwbitz/docker-stack-iac/commit/ad009f2eca95f18dc672d548500835a1a155d0af))
* **gpu-bench:** set the ONNX IR version ([590540a](https://github.com/cwbitz/docker-stack-iac/commit/590540aa639b9ac9e5a89fd0601c3021677bc28a))
* **helpers:** keep control-node tasks unprivileged under become ([80fe91f](https://github.com/cwbitz/docker-stack-iac/commit/80fe91f9c36d47c15c660250c6733ffca9936401))
* **helpers:** remove orphaned containers when a disabled stack has no compose file ([acdfb7d](https://github.com/cwbitz/docker-stack-iac/commit/acdfb7d1086542b314d26769a67786343a9a2603))
* **helpers:** resolve ansible-vault from the running interpreter ([2dab1b7](https://github.com/cwbitz/docker-stack-iac/commit/2dab1b7ffe4957096ea493f99c49f56d4079ed48))
* **helpers:** retry the Cloudflare zone lookup ([729896f](https://github.com/cwbitz/docker-stack-iac/commit/729896fed5f3ecd335f80a31c913680952ba22cc))
* **helpers:** write vault files with alphabetically sorted keys ([86e9e86](https://github.com/cwbitz/docker-stack-iac/commit/86e9e8619fa56f0685071e743cdd2c4ff54e203a))
* **hms:** adapt qBittorrent, Jellyfin and Subgen to the new images ([9abba38](https://github.com/cwbitz/docker-stack-iac/commit/9abba385c511c22619fe1544a86915cc34569140))
* **hms:** bound the EPG grab memory ([59a6a62](https://github.com/cwbitz/docker-stack-iac/commit/59a6a62a4123485eadb1d4fe5a15c749df820775))
* **hms:** default qBittorrent macvlan to off ([e9f91ef](https://github.com/cwbitz/docker-stack-iac/commit/e9f91ef365d97f144fa224a8e2129539e4d0214c))
* **hms:** keep the installed plugin list when the post-removal read is skipped ([f3880fa](https://github.com/cwbitz/docker-stack-iac/commit/f3880fadd29742afd8a5c60681c22a2685e5fd7b))
* **hms:** keep XC credentials valid when the vault loses an entry ([ced6fd4](https://github.com/cwbitz/docker-stack-iac/commit/ced6fd48fc6c33edc81f44d0413176b197910b14))
* **hms:** leave unconfigured Servarr apps open until the wizard runs ([1f0860a](https://github.com/cwbitz/docker-stack-iac/commit/1f0860a5895a214370bec4df71d0c0b65f1c2f1d))
* **hms:** let storyteller's worker own its folders ([6880b37](https://github.com/cwbitz/docker-stack-iac/commit/6880b37b2c4f877aafcbe52edb875fd837973e23))
* **hms:** make the dispatcharr dry-run work under --check ([c8e625e](https://github.com/cwbitz/docker-stack-iac/commit/c8e625ebf5258491ba99a124f63379ce104815c8))
* **hms:** page through the channel list past the api cap ([9ae5985](https://github.com/cwbitz/docker-stack-iac/commit/9ae598526ef2c63452acfc952c8b9de9550d3196))
* **hms:** page through the channel list when matching the guide ([0d9facc](https://github.com/cwbitz/docker-stack-iac/commit/0d9facc54388b606494f9b95b1aa3e3295283ef8))
* **hms:** point bindery at the download client's completed folder ([23dbdb7](https://github.com/cwbitz/docker-stack-iac/commit/23dbdb73692d2dd9a4e03a755cf8d9fe010af4f6))
* **hms:** proxy the upstream root-relative HLS paths ([4f41153](https://github.com/cwbitz/docker-stack-iac/commit/4f41153c742877eb966ed47f086f610d809f0e7b))
* **hms:** register remove_plugins in the example-knob audit ([1b45972](https://github.com/cwbitz/docker-stack-iac/commit/1b45972470b5c4de2a98efeda406621602e3e424))
* **hms:** serve calibre-web-automated on its own subdomain ([f38e4f8](https://github.com/cwbitz/docker-stack-iac/commit/f38e4f8c85271c139978d28e1005b36172a1a6f6))
* **hms:** skip stream urls the panel refuses to store ([e6ffb31](https://github.com/cwbitz/docker-stack-iac/commit/e6ffb315a387a63e47b2bac2fd56611c98bd416a))
* **hms:** stage the refresh files on the host before copying them in ([b0db61c](https://github.com/cwbitz/docker-stack-iac/commit/b0db61c1a4cbf11e9514488135da39f3f8c98b9e))
* **hms:** stop the indexer schema call stalling on the definition fetch ([bd7a56b](https://github.com/cwbitz/docker-stack-iac/commit/bd7a56b73ca89a9ad88aeead32db5a5cb7545d96))
* **hms:** sync channels after a playlist upload ([3af09cb](https://github.com/cwbitz/docker-stack-iac/commit/3af09cbcb6992460fe59e013896e5a22d754c57b))
* **hms:** tag the isolation tasks and keep check mode clean ([daefc1e](https://github.com/cwbitz/docker-stack-iac/commit/daefc1e9f452144095f817ec0a03f62eaeb7a026))
* **hms:** use a Chrome build version that is not an address literal ([b363283](https://github.com/cwbitz/docker-stack-iac/commit/b363283b226b67a1fcf1f50fdf04796d23ba8a0e))
* **hostkeys:** refuse to replace a changed host key silently ([f220edd](https://github.com/cwbitz/docker-stack-iac/commit/f220edd55e0f4f9dd7c01b06ecd803693e98a37f))
* **idempotency:** stop reporting read-only probe and cleanup steps as changed ([cf27d8b](https://github.com/cwbitz/docker-stack-iac/commit/cf27d8b75f9b9eaea91b5adbd39adb3c1bc249cf))
* **immich:** wait for the metadata table and upsert OAuth settings ([787211e](https://github.com/cwbitz/docker-stack-iac/commit/787211e60dab40f296083c62d4862c9a3575db39))
* **infra:** bound the CrowdSec web UI history sync so it can finish ([d8c6904](https://github.com/cwbitz/docker-stack-iac/commit/d8c6904e9727be94df632ed52a0c4984a09e6643))
* **infra:** expose the CrowdSec importer knobs and key web UI passwords by host ([1fd5125](https://github.com/cwbitz/docker-stack-iac/commit/1fd5125ea2e2af240ed610e7836b831b72200b95))
* **infra:** render a comment-only Traefik routers file when the list is empty ([50e2711](https://github.com/cwbitz/docker-stack-iac/commit/50e271126490fc3017a1d1300c10bd139fb909c6))
* **infra:** retry the Remnawave HY2 certificate step on transient ACME timeouts ([f4f4135](https://github.com/cwbitz/docker-stack-iac/commit/f4f413560d060d842fefd6814f3c98355a42d0f2))
* **infra:** stop the blocklist importer from pushing to a missing Pushgateway ([92d75a0](https://github.com/cwbitz/docker-stack-iac/commit/92d75a013efb15cf4add4259fd92d7dd578b8c82))
* **inventory:** write boolean container attributes as YAML true/false ([3e1a6f4](https://github.com/cwbitz/docker-stack-iac/commit/3e1a6f46b389fee8027193de38239997a66e6b9a))
* **iptv:** assign each shared stream URL to one playlist entry ([e9d8958](https://github.com/cwbitz/docker-stack-iac/commit/e9d895862dd2ec6557f986828af10ce5f6b40590))
* **iptv:** derive the country from the feed broadcast area ([d121d4d](https://github.com/cwbitz/docker-stack-iac/commit/d121d4d6d68c9ea868134a2d6ff4f90e2798929b))
* **iptv:** label regional feeds by their broadcast country ([28f1b95](https://github.com/cwbitz/docker-stack-iac/commit/28f1b953e85703007cb7512013cc577127849675))
* **iptv:** prefer a single title country over the feed ([8991aa3](https://github.com/cwbitz/docker-stack-iac/commit/8991aa32945d3042d7a3e75761e5b19fc9d3fafe))
* **iptv:** recognise the country spellings iptv-org uses ([19a785f](https://github.com/cwbitz/docker-stack-iac/commit/19a785f1d3cf80419bf56068cbfd612f89fc389c))
* **iptv:** refresh channel overrides from the synced row ([0847bb7](https://github.com/cwbitz/docker-stack-iac/commit/0847bb7a40c60738399ed2f2c5fae552a52ba4f1))
* **iptv:** retry transient backup source fetches ([4cce901](https://github.com/cwbitz/docker-stack-iac/commit/4cce901469d05d65b20ca75c3e6c3296bfd056ed))
* **iptv:** retry transient profile channel fetches ([a0f164f](https://github.com/cwbitz/docker-stack-iac/commit/a0f164fa8e83f4cd5195c7eb2fe9564a1d31da6c))
* **iptv:** run the helper scripts with a PyYAML-capable interpreter ([e94a9bb](https://github.com/cwbitz/docker-stack-iac/commit/e94a9bb799f500ef8ecc5cfd523ce80ecf220ad3))
* **komga:** skip the local-filesystem checks for library files ([d79baa7](https://github.com/cwbitz/docker-stack-iac/commit/d79baa7a442d71897b90660c3f65e5d1f1e38256))
* **list:** remove the vault path from endpoint output ([bdc2238](https://github.com/cwbitz/docker-stack-iac/commit/bdc2238fe4cb958878437110bb706141b0bbbb5c))
* **list:** skip API-only containers when auditing UI entries ([acd7e95](https://github.com/cwbitz/docker-stack-iac/commit/acd7e95ed99a2dfb8d7dd6eaf33ee60726048c14))
* **make:** prune the shumoku token when rebuilding a host ([369684d](https://github.com/cwbitz/docker-stack-iac/commit/369684dfec5f5a3e55c66405274fe325f8f5ed6e))
* **make:** resolve the REBUILD prune host from deployable hosts ([1157c45](https://github.com/cwbitz/docker-stack-iac/commit/1157c452c15b97c18411c679e90461fe43ee8e26))
* **make:** retry ssh-keyscan and keep only SSH host keys ([4974540](https://github.com/cwbitz/docker-stack-iac/commit/4974540f4253ea80cafb6df06238b52b0791797e))
* **make:** strip blank lines from the scaffolded vault ([0d8601d](https://github.com/cwbitz/docker-stack-iac/commit/0d8601de7bf40524741cc8e65e1ca3e4433b6226))
* **mirrors:** classify the derived registry mirrors var ([9f0bb72](https://github.com/cwbitz/docker-stack-iac/commit/9f0bb7255b93996ff5ccc32238055aff7e53880e))
* **mirror:** tolerate an unset or trailing-slash proxy knob ([29e3ec8](https://github.com/cwbitz/docker-stack-iac/commit/29e3ec89c59f7e38504e747116da5c2ba6e1ba0a))
* **monitoring:** enable the node_exporter collectors the dashboards need ([e7fb6e3](https://github.com/cwbitz/docker-stack-iac/commit/e7fb6e3c215baa498e171d82b0352f62521c4b65))
* **netbird:** mount the D-Bus socket so systemd-resolved serves the mesh zone ([40803e0](https://github.com/cwbitz/docker-stack-iac/commit/40803e01921cfe7d028ae16c664a6eef775b7465))
* **netbox:** align the reconciler with the NetBox 4.7 API ([1e9918a](https://github.com/cwbitz/docker-stack-iac/commit/1e9918a18f6ec977ee4c47f376a235f70946d73e))
* **netbox:** skip lookups by a synthetic parent id in check mode ([6cf6cd5](https://github.com/cwbitz/docker-stack-iac/commit/6cf6cd5a8c1cd3902ed2573cf18c9532921112e7))
* **nextcloud:** wait for occ and parse the app list ([a4b48d2](https://github.com/cwbitz/docker-stack-iac/commit/a4b48d29c900961fb5badc1acda4b66cf7221ef4))
* **nginx-iptv:** reload only when the proxy config changed ([d671e9d](https://github.com/cwbitz/docker-stack-iac/commit/d671e9dc516b2ea23b4624ad22e75031d1950a65))
* **observability:** align the Traefik dashboard Up panel with its row ([b9a1eed](https://github.com/cwbitz/docker-stack-iac/commit/b9a1eedb610b62251cbb995ee35ea308add082db))
* **observability:** audit the CrowdSec dashboard expressions ([a075dbd](https://github.com/cwbitz/docker-stack-iac/commit/a075dbd3270a65529303aa6733bec6a5920daddb))
* **observability:** create the Prometheus file_sd directory before copying ([4278866](https://github.com/cwbitz/docker-stack-iac/commit/4278866237f80293fc764baccc0e567caf3e9c3e))
* **observability:** declare one scrape cadence so rate() panels fill ([cf16053](https://github.com/cwbitz/docker-stack-iac/commit/cf16053d8fcb6caf5d4b831e5e90566ed065b764))
* **observability:** drop the stale click URL from the contact-point test ([866d656](https://github.com/cwbitz/docker-stack-iac/commit/866d656e98486d6eca81af3d055143494f488fd8))
* **observability:** expand every dashboard row by default ([1983026](https://github.com/cwbitz/docker-stack-iac/commit/19830265b9931e30dadf3c80a3c7f298f97f490f))
* **observability:** keep the dashboards settings probe check-safe ([969cee0](https://github.com/cwbitz/docker-stack-iac/commit/969cee08a92690156fc35f265ea19dd73ed46df9))
* **observability:** keep Vega panels finite without query results ([496cfeb](https://github.com/cwbitz/docker-stack-iac/commit/496cfeb220ba8278fba6ee701e35d471928bd7f5))
* **observability:** label the CrowdSec alert and decision panels with their source ([f059b58](https://github.com/cwbitz/docker-stack-iac/commit/f059b58d6b730508a0718761ab5f5852c884c811))
* **observability:** only predict a full disk while free space is low ([c6da6ac](https://github.com/cwbitz/docker-stack-iac/commit/c6da6ac045491ba23be45dfd976b3756a99330bd))
* **observability:** publish Loki on a non-internal network too ([78053dc](https://github.com/cwbitz/docker-stack-iac/commit/78053dce4132204454c5c24d8568f6b7ca76a292))
* **observability:** publish Loki on an explicit bind address ([0690f49](https://github.com/cwbitz/docker-stack-iac/commit/0690f491c2f64e109cd3792e15db556647c935bc))
* **observability:** repair the node-exporter status and speed panels ([52a06f4](https://github.com/cwbitz/docker-stack-iac/commit/52a06f460e544dc6bc1deff053d117c05d753bc1))
* **observability:** retry the NetBird peers query on transient timeouts ([8ec90e7](https://github.com/cwbitz/docker-stack-iac/commit/8ec90e7e6d3d052c5a4a24e346b451e3c811aa33))
* **observability:** sample the NetBird API exporter on its own cadence ([8163f92](https://github.com/cwbitz/docker-stack-iac/commit/8163f9270cc2560c89641c4456448a3996f3a147))
* **observability:** tidy the GPU dashboard's table columns ([3c9db9b](https://github.com/cwbitz/docker-stack-iac/commit/3c9db9bbae3d064ae659e44b900c819633f08ec6))
* **observability:** widen the netbird exporter scrape window ([d4502a2](https://github.com/cwbitz/docker-stack-iac/commit/d4502a20ca259c1c15802a68456406e9482e1f7f))
* **observability:** write valid Dashboards search sources ([73555e7](https://github.com/cwbitz/docker-stack-iac/commit/73555e774e7b6b5c4a05811181198d14cb7e64c7))
* **opensearch:** retry the GeoIP download and refresh truncated files ([87f9393](https://github.com/cwbitz/docker-stack-iac/commit/87f9393f649222a500e9769cfa18769400fb864c))
* **playbooks:** never escalate privilege on control-node plays ([bf028c6](https://github.com/cwbitz/docker-stack-iac/commit/bf028c62d557bbfd5515a2f1b74bd75bf87c2d09))
* **privacy:** reject vault backups left in the tree ([e4b0f2a](https://github.com/cwbitz/docker-stack-iac/commit/e4b0f2ae31482488e6cdb45f395e3d8b0cc588da))
* **productivity:** define the missing apprise configuration key and image version ([0d2d6df](https://github.com/cwbitz/docker-stack-iac/commit/0d2d6dfc4f9aab48ab487f436c719ca2ef374df6))
* **remnawave:** define the panel node-key variable ([92365f8](https://github.com/cwbitz/docker-stack-iac/commit/92365f82e156c1c23cd4848f11a1d0745f9831d6))
* **remnawave:** listen on IPv6 and drop the obsolete rule type ([1d7298a](https://github.com/cwbitz/docker-stack-iac/commit/1d7298a596867aa7319b645bad2928c040e79f60))
* **remnawave:** read the panel topology in check mode ([b621ec0](https://github.com/cwbitz/docker-stack-iac/commit/b621ec098e6600408c818034443b41a1d23463c9))
* **remnawave:** recreate the node key only when it is missing ([ce689db](https://github.com/cwbitz/docker-stack-iac/commit/ce689db00485d0300a6a78326af7f6d57a335e0f))
* **repo:** anchor the vault-backup ignore to the repo root ([57484bd](https://github.com/cwbitz/docker-stack-iac/commit/57484bde683cb16c6b15d536bbc9342d2d071028))
* **restore:** extract archives before wiping volumes and validate dumps ([60ce6a8](https://github.com/cwbitz/docker-stack-iac/commit/60ce6a8e53b0f2bf3e45cdc32a56c16fe1456a50))
* **sabnzbd:** pin the URL base under /sabnzbd ([2c7985f](https://github.com/cwbitz/docker-stack-iac/commit/2c7985ff7d90e667f87d44ccc1fc027d4f4700b8))
* **security:** hide the Seerr environment file from diffs ([09f273c](https://github.com/cwbitz/docker-stack-iac/commit/09f273cab0fa441df058da65825e5c83aa3509f7))
* **security:** keep generated secrets out of world-readable files and logs ([d31ec2f](https://github.com/cwbitz/docker-stack-iac/commit/d31ec2fda79a3cefefcc1319b5d1771ae9e258bd))
* **security:** read the arr and Immich secrets from the stack .env ([17d6fce](https://github.com/cwbitz/docker-stack-iac/commit/17d6fce69c4926ca8e8614134a0d3244ee13b7ef))
* **services:** remove host units when a container is disabled ([526948a](https://github.com/cwbitz/docker-stack-iac/commit/526948ab261b389321e3675ade2a78eedf351a92))
* **site:** interpolate the management-address fail message ([09edbf3](https://github.com/cwbitz/docker-stack-iac/commit/09edbf34c643bb08fdfe564642f37ef956dafa84))
* **sshd:** accept prohibit-password alias and retry the key probe ([96ab10c](https://github.com/cwbitz/docker-stack-iac/commit/96ab10cea2c77e6ec954a1a5c3b9bbd9dd5d542f))
* **sshd:** remove the hardening drop-in when the opt-in is off ([4b20da3](https://github.com/cwbitz/docker-stack-iac/commit/4b20da3c0d5870def2fe1ad9a4d000b8db42c8cc))
* **ssh:** read the ssh_keys map with the legacy path fallback ([1075e80](https://github.com/cwbitz/docker-stack-iac/commit/1075e8088d408ea7906448b7d6c6209dfc187c3b))
* **sub-store:** allow the frontend origin in CORS ([1eb4dbc](https://github.com/cwbitz/docker-stack-iac/commit/1eb4dbc6dc66d366afe03e5ea13cb5afc263242c))
* **sub-store:** mount state at the app data path ([e44a25e](https://github.com/cwbitz/docker-stack-iac/commit/e44a25e258fd66933ba533a05b999c06d2930d66))
* **sub-store:** route the Remnawave hostname through the home DNS ([6247eac](https://github.com/cwbitz/docker-stack-iac/commit/6247eac90909972f889ea6e4a979e0b65f9456e1))
* **traefik:** give the ACME DNS-01 challenge time to propagate ([fec45d0](https://github.com/cwbitz/docker-stack-iac/commit/fec45d078649debeed2f8f3dd7c0af3b0092ef38))
* **traefik:** pin egress as the published edge default ([30a37f6](https://github.com/cwbitz/docker-stack-iac/commit/30a37f63c523686080ba4ad37d9d18a127b616c2))
* **traefik:** pin the ACME volume to a stable name ([25f828f](https://github.com/cwbitz/docker-stack-iac/commit/25f828f9ec619b86222720953684765c27b5639f))
* **vault:** keep the editor temp file beside the vault ([9e403d5](https://github.com/cwbitz/docker-stack-iac/commit/9e403d54b19ad6d95a88cc9323c8e04c1830adc4))
* **vault:** refuse a vault edit that would drop newly written secrets ([0c28181](https://github.com/cwbitz/docker-stack-iac/commit/0c28181d2582704b7cc7e62c600778ac79db2d1c))


### Performance Improvements

* **observability:** bound cadvisor cardinality and the Prometheus heap ([f8a58ce](https://github.com/cwbitz/docker-stack-iac/commit/f8a58cec9eea7909fde0f718edd44c582a8a365f))


### Code Refactoring

* **apps:** move app admin username knobs under users.admin.name ([96f42d2](https://github.com/cwbitz/docker-stack-iac/commit/96f42d25fa1fa9b6009fcd4faf43ac46199f1b61))
* **backup:** unify named-volume names and the dump/backup map ([95e937e](https://github.com/cwbitz/docker-stack-iac/commit/95e937e39c3f604987fc06d81428c7913fbc3788))
* **bootstrap:** rename the automation account from ansible to iac ([d6cd0b0](https://github.com/cwbitz/docker-stack-iac/commit/d6cd0b0781f57c1759dc83ca25b022c33c618d49))
* **config:** complete the active per-host knob surface ([2dc9828](https://github.com/cwbitz/docker-stack-iac/commit/2dc9828ee1bc8fa04d1dc0b9e25bb92be8afe8f3))
* **config:** hand operator configuration to per-host .config fragments ([d4d9195](https://github.com/cwbitz/docker-stack-iac/commit/d4d9195511c25ae61660eb74946835042abb989e))
* **config:** move host knobs and shared pins out of group_vars ([d195be7](https://github.com/cwbitz/docker-stack-iac/commit/d195be7b7026ca17fc5a17973758b1cc24e53d9b))
* **dev:** append per-host tuning to GitLab and Infisical ([612556b](https://github.com/cwbitz/docker-stack-iac/commit/612556b04af73014651d2b32f33c1fc68325c06d))
* **dispatcharr:** rename the source manifest accounts to providers ([4e29485](https://github.com/cwbitz/docker-stack-iac/commit/4e2948516681c1bdba65b86d1a959c07e4761c92))
* **hms:** drop the Storyteller Bindery instance ([863116c](https://github.com/cwbitz/docker-stack-iac/commit/863116ceaa23f9bc5710f8ba96de97fb2bddf696))
* **infra:** hand CrowdSec's configuration to the operator ([3ef0cbd](https://github.com/cwbitz/docker-stack-iac/commit/3ef0cbd539cca5c56c98ca2dcd13601a88f5c9a6))
* **infra:** own only the edge wiring, tune per host ([7ad1716](https://github.com/cwbitz/docker-stack-iac/commit/7ad171653463adf8cda639694d3c8bedc5e11beb))
* **infra:** render only Traefik's entrypoints and providers ([6a5f031](https://github.com/cwbitz/docker-stack-iac/commit/6a5f03122858b82a2d2b836239cb4d8de05eedde))
* **inventory:** rename the connection wiring and admin switch ([909903c](https://github.com/cwbitz/docker-stack-iac/commit/909903cb77d4aae20bc61264299cb8d7233ad741))
* **inventory:** source host addressing and settings from the inventory ([764078f](https://github.com/cwbitz/docker-stack-iac/commit/764078f825f77f0f7835332e4a6fdc8ddc98bb01))
* **make:** unify host rebuild handling under FORCE ([1325101](https://github.com/cwbitz/docker-stack-iac/commit/1325101d3064915e8423f0a656e7dce0407a21da))
* **mirrors:** rename registry_mirror_gitlab to gitlab_registry_mirror ([af17764](https://github.com/cwbitz/docker-stack-iac/commit/af177644471bddfe9d72466d44d95c617ed2d37e))
* **observability:** hand Grafana's provisioning to the operator ([02aed35](https://github.com/cwbitz/docker-stack-iac/commit/02aed354e06e2057d7b72be171597cfe8d0797c6))
* **observability:** own only the required minimum, tune per host ([903a5dd](https://github.com/cwbitz/docker-stack-iac/commit/903a5dd5698046ce642b25e2b27c58b01c5a6800))
* **observability:** render only the startup minimum, not the wiring ([9ed224d](https://github.com/cwbitz/docker-stack-iac/commit/9ed224d42452f76038a009fb69e7b1127989dc35))
* **productivity:** own only the required minimum, tune per host ([8e190a5](https://github.com/cwbitz/docker-stack-iac/commit/8e190a5e4b92174d5670f8026e27835f93f05bae))
* **productivity:** remove the opencloud component ([6d4ea50](https://github.com/cwbitz/docker-stack-iac/commit/6d4ea50171c16c9e5ccb2c8de8e6cd4ba5ed6700))
* **ssh:** key-first identities and opt-in admin account ([31a909a](https://github.com/cwbitz/docker-stack-iac/commit/31a909a8d3c36e2fc191979bdc0c7215a993ca78))
* **ssh:** move the connection identities to the ssh_keys map ([f5d3dc2](https://github.com/cwbitz/docker-stack-iac/commit/f5d3dc269408872f3973e6c07735023a42f12733))
* **vault:** rename user password keys to vault_user_* ([680ca74](https://github.com/cwbitz/docker-stack-iac/commit/680ca744c3f5bb25b81e9233f10c6cbf7e153808))
* **vault:** single-vault model and consistent variable naming ([59ee425](https://github.com/cwbitz/docker-stack-iac/commit/59ee425e1616f6768e40771b2c5c941ad395aacf))
