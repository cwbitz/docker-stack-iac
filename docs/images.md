# Image versions

Every compose template renders tags through role vars (`<role>/vars/main.yml`) or the shared pins in `playbooks/vars/versions.yml` / `roles/helpers/vars/main.yml`, and each var carries a `# renovate: datasource=docker depName=<image>` annotation so Renovate keeps it current (see `renovate.json`). This table is the component → variable map (tags are deliberately not listed here to avoid a second source of truth): when adding a component, add the role version var, the `# renovate:` annotation above it, and a row here. The CrowdSec bouncer is a Traefik plugin, not an image (`traefik_crowdsec_plugin_version`, tracked from `maxlerebourg/crowdsec-bouncer-traefik-plugin` GitHub releases). NetBox runs its upstream image with no plugins; Shumoku serves the topology view from its API (`shumoku_version`).


| Component | Registry | Version var |
|---|---|---|
| socket-proxy | ghcr | `socket_proxy_version` |
| crowdsec | dockerhub | `crowdsec_version` |
| crowdsec-web-ui | ghcr | `crowdsec_web_ui_version` |
| crowdsec-blocklist-import | ghcr | `crowdsec_blocklist_import_version` |
| traefik | dockerhub | `traefik_version` |
| authentik-server | ghcr | `authentik_version` |
| authentik-proxy | ghcr | `authentik_version` |
| arcane | ghcr | `arcane_version` |
| dockhand | dockerhub | `dockhand_version` |
| borg-ui | dockerhub | `borgui_version` |
| remnawave | dockerhub | `remnawave_version` |
| remnawave-subscription-page | dockerhub | `remnawave_subscription_page_version` |
| remnawave-db (postgres) | dockerhub | `remnawave_db_version` |
| remnawave-redis (valkey) | dockerhub | `remnawave_valkey_version` |
| certbot-dns-cloudflare (HY2 TLS) | dockerhub | `remnawave_certbot_version` |
| grafana | dockerhub | `grafana_version` |
| prometheus | ghcr | `prometheus_version` |
| loki | dockerhub | `loki_version` |
| tempo | dockerhub | `tempo_version` |
| pyroscope | dockerhub | `pyroscope_version` |
| alloy | dockerhub | `alloy_version` |
| nvidia-gpu-exporter | ghcr | `nvidia_gpu_exporter_version` |
| amd-gpu-exporter | dockerhub | `amd_gpu_exporter_version` |
| opensearch | ghcr | `opensearch_version` |
| opensearch-dashboards | ghcr | `opensearch_dashboards_version` |
| fluent-bit | dockerhub | `fluent_bit_version` |
| netbird-api-exporter | ghcr | `netbird_exporter_version` |
| blackbox-exporter | ghcr | `blackbox_exporter_version` |
| homarr | ghcr | `homarr_version` |
| searxng | dockerhub | `searxng_version` |
| postgres | dockerhub | `postgres_version` |
| valkey | dockerhub | `valkey_version` |
| vaultwarden | ghcr | `vaultwarden_version` |
| netbird | ghcr | `netbird_version` |
| sub-store | dockerhub | `substore_version` |
| nextcloud | dockerhub | `nextcloud_version` |
| imaginary | ghcr | `imaginary_version` |
| notify-push | ghcr | `notify_push_version` |
| whiteboard | ghcr | `whiteboard_version` |
| n8n | ghcr | `n8n_version` |
| n8n-sandbox (api/runner/certs/sandbox) | ghcr | `n8n_sandbox_version` |
| couchdb | dockerhub | `obsidian_version` |
| ntfy | dockerhub | `ntfy_version` |
| apprise | dockerhub | `apprise_version` |
| changedetection.io | ghcr | `changedetection_version` |
| mdd-sim-gateway-control | ghcr | `mdd_sim_gateway_control_version` |
| mdd-sim-gateway-hardware | ghcr | `mdd_sim_gateway_hardware_version` |
| mdd-sim-gateway-egress | ghcr | `mdd_sim_gateway_egress_version` |
| mdd-sim-gateway-engine | ghcr | `mdd_sim_gateway_engine_version` |
| netbox | ghcr | `netbox_version` |
| shumoku | ghcr | `shumoku_version` |
| gitlab-ce | dockerhub | `gitlab_version` |
| gitlab-runner | dockerhub | `gitlab_runner_version` |
| infisical | dockerhub | `infisical_version` |
| infisical-redis | dockerhub | `infisical_redis_version` |
| it-tools | dockerhub | `it_tools_version` |
| qbittorrent | ghcr | `qbittorrent_version` |
| sabnzbd | ghcr | `sabnzbd_version` |
| prowlarr | ghcr | `prowlarr_version` |
| autobrr | ghcr | `autobrr_version` |
| jellyfin | ghcr | `jellyfin_version` |
| flaresolverr | ghcr | `flaresolverr_version` |
| bazarr | ghcr | `bazarr_version` |
| recyclarr | ghcr | `recyclarr_version` |
| cleanuparr | ghcr | `cleanuparr_version` |
| seerr | ghcr | `seerr_version` |
| radarr | ghcr | `radarr_version` |
| sonarr | ghcr | `sonarr_version` |
| whisparr | ghcr | `whisparr_version` |
| subgen | dockerhub | `subgen_version` |
| dispatcharr | ghcr | `dispatcharr_version` |
| epg (iptv-org) | ghcr | `epg_version` |
| nginx-iptv | dockerhub | `nginx_iptv_version` |
| lidarr | ghcr | `lidarr_version` |
| navidrome | ghcr | `navidrome_version` |
| feishin | ghcr | `feishin_version` |
| bindery | ghcr | `bindery_version` |
| kapowarr | dockerhub | `kapowarr_version` |
| komga | dockerhub | `komga_version` |
| calibre-web-automated | ghcr | `calibre_web_automated_version` |
| audiobookshelf | ghcr | `audiobookshelf_version` |
| storyteller | gitlab | `storyteller_version` |
| immich-server | ghcr | `immich_server_version` |
| immich-machine-learning | ghcr | `immich_ml_version` |
| immich-postgres | ghcr | `immich_postgres_version` |
| immich-redis (valkey) | dockerhub | `immich_valkey_version` |
| collabora (CODE) | dockerhub | `collabora_version` |
| cadvisor | ghcr | `cadvisor_version` |

Throwaway helper images are tracked the same way: `sqlite_version` (SQLite `.backup` container), `alpine_version` (named-volume ownership init for non-root runtimes, e.g. ntfy; also the backup volume-staging tar container) and `hash_password_version` (Authelia image deriving Vaultwarden's Argon2id, ntfy's bcrypt and Traefik internal-API basic-auth hashes — it ships both hashers, so no package-manager install runs). An image shared by more than one role is pinned in `playbooks/vars/versions.yml` and loaded by the consuming plays with `vars_files` (`socket_proxy_version`, used by the `infra` read-only edge proxy and the privileged per-stack proxy the `backup` role's borg-ui ships; `alpine_version`, used by `db`/`productivity`/`hms`/`backup` and the restore playbook). Renovate also tracks the control-node toolchain: `ansible-core`/`python` (`.tool-versions`, asdf/mise manager) and `ansible-lint` (`.tool-versions`, mise pipx backend — tracked as a PyPI dependency), plus the Galaxy collections in `requirements.yml` (ansible-galaxy manager, exact pins). All toolchain/CI updates are flagged `review-required` (never automerged).

