# Architecture

Execution model, deploy phases, Docker networks, storage roots and TLS.

Docker apps are rendered to `/home/<data_user>/stacks/<app>/docker-compose.yml` and applied with `community.docker.docker_compose_v2` (project_src). Docker networks (owned by the `docker` role, tag `network`, hardcoded in `roles/docker/tasks/main.yml`): `ingress_net` (172.20.0.0/16, edge/inbound + Traefik routing), `backend_net` (172.21.0.0/16, `internal: true`, no egress), `egress_net` (172.23.0.0/16, outbound-only for internal services), `hms_net` (172.22.0.0/16), `macvlan_net` (the per-host `docker_network_macvlan_subnet` / `_gateway` from `host_vars/<host>/main.yml`). `backend_net` has no egress, so internal services needing internet (CrowdSec collections/CAPI, Authentik worker SMTP, Traefik for the CrowdSec bouncer plugin download) attach `egress_net` as well. Data roots are per node in `host_vars/<hostname>/main.yml` (`data_path` + `media_dir`/`downloads_dir`/`app_config_dir`), with full paths (`media_storage_root`, `downloads_storage_root`, `default_app_config_root`) derived in the committed `inventory/group_vars/all/main.yml`. Containers that link or move files between a download and a library mount `data_path` once at `/data` (see [hms.md](components/hms.md#shared-data-root-hardlinks-and-4k-roots)); splitting media and downloads into separate mounts breaks hardlinks and atomic moves.

TLS for Traefik uses Cloudflare DNS-01; ACME environment selectable via `traefik_acme_env` (`production`/`staging`) in `roles/infra/defaults/main.yml`. Keep `staging` for validation runs.

