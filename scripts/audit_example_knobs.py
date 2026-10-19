#!/usr/bin/env python3
"""Audit inventory/host_vars/example/main.yml against the project's knobs.

The example is the redacted template ``make host-init`` copies for a new host.
Unlike the single-service projects this example is a TYPICAL host, not a full
defaults mirror (the bulk of the surface derives from the ``containers`` map and
lives in group_vars), so this audit (run by ``make lint`` / CI) guarantees the
two directions that keep the classification complete:

* **Coverage** — every variable declared in ``roles/*/defaults/main.yml`` or
  ``inventory/group_vars/*/main.yml`` is explicitly classified below (REQUIRED —
  shown in the example — or WIRING / DERIVED / VAULT_BOUND / INTERNAL / TOOLING).
  A newly declared knob that is not classified fails, so nothing falls through
  silently; promote it to the example when it becomes an operator knob.
* **Reverse** — every key in the example is either a declared knob or an explicit
  EXTRA (a template value read directly by a play/task), so a typo or a stale key
  fails.
* **Presence** — every REQUIRED knob must be present in the example (active or
  commented).

Standard library only (like the other scripts/), so a plain `python3` can run it.

Usage: audit_example_knobs.py [repo root]      # exit 1 with a report on failure
"""
from __future__ import annotations

import glob
import os
import re
import sys

EXAMPLE = "inventory/host_vars/example/main.yml"

# --- Classification (explicit; keep in sync with the project) ----------------
# Knobs the example MUST show (the per-host operator surface of a typical host).
REQUIRED = {
    "create_admin_account",
    "borgui_api_configure",
    "borgui_api_cron",
    "borgui_api_repo_name",
    "borgui_api_repo_path",
    "borgui_api_schedule_enabled",
    "borgui_api_source_dirs",
    "docker_registry_mirrors",
    "github_proxy",
    "gitlab_puma_workers",
    "gitlab_sidekiq_max_concurrency",
    "monitoring_enabled",
    "netbird_discovery_enabled",
    "netbird_management_url",
    "prometheus_admin_api_enabled",
    "prometheus_extra_crowdsec_targets",
    "prometheus_extra_node_exporters_endpoint",
    "registry_mirror_gitlab",
    "remnawave_acme_email",
    "remnawave_hy2_obfs_enabled",
    "remnawave_hy2_obfs_packet_size",
    "remnawave_hy2_port",
    "remnawave_hy2_server_name",
    "remnawave_initial_user",
    "remnawave_reality_port",
    "remnawave_reality_server_name",
    "remnawave_reality_short_ids",
    "remnawave_reality_target",
    "remnawave_subdomain",
    "remnawave_subscription_subdomain",
    "sso_identity",
    "sshd_hardening_enabled",
    "sshd_permit_root_login",
    "timezone",
    "collabora_admin_username",
    "collabora_subdomain",
    "qbittorrent_webui_username",
    "remnawave_admin_username",
    "borgui_api_username",
    "traefik_api_user",
    "apprise_config_key",
    "nextcloud_cache_host",
    "nextcloud_db_host",
    "nextcloud_trusted_domains",
    "postgres_container",
    "searxng_engines",
}

# Example keys that are not role/group defaults: values a play or task reads
# directly (documented template knobs).
EXTRA = {
    "acme_email",
    "anchor",
    "app_admin_email",
    "app_config_dir",
    "backup",
    "borgmatic",
    "borgui",
    "cloudflare_api_token",
    "containers",
    "data_path",
    "data_pgid",
    "data_puid",
    "data_user",
    "dev",
    "docker_network_macvlan_gateway",
    "docker_network_macvlan_subnet",
    "domain_name",
    "downloads_dir",
    "email",
    "gitlab",
    "groups",
    "hms",
    "hwaccel_backend",
    "hwaccel_enabled",
    "instance",
    "jellyfin",
    "macvlan",
    "media_dir",
    "password",
    "radarr",
    "sonarr",
    "username",
}

# SSH connection wiring + the control-node core range: not per-host knobs.
WIRING = {
    "ansible_core_allow_untested",
    "ansible_core_max_version",
    "ansible_core_min_version",
    "ansible_password",
    "ansible_ssh_common_args",
    "ansible_ssh_private_key_file",
    "ansible_user",
    "ssh_identities",
    "ssh_identity",
}

# Derived from the ``containers`` map at run time (one source of truth).
DERIVED = {
    "alloy_enabled",
    "apprise_enabled",
    "arcane_enabled",
    "arcane_oidc_enabled",
    "audiobookshelf_enabled",
    "bazarr_enabled",
    "bindery_abs_enabled",
    "bindery_cwa_enabled",
    "bindery_st_enabled",
    "borgmatic_enabled",
    "borgmatic_loki_enabled",
    "borgui_enabled",
    "borgui_oidc_enabled",
    "calibre_web_automated_enabled",
    "cleanuparr_enabled",
    "collabora_enabled",
    "dispatcharr_enabled",
    "dockhand_enabled",
    "dockhand_oidc_enabled",
    "feishin_enabled",
    "flaresolverr_enabled",
    "gitlab_enabled",
    "gitlab_oidc_enabled",
    "grafana_enabled",
    "grafana_oidc_enabled",
    "homarr_enabled",
    "immich_enabled",
    "immich_hwaccel_backend",
    "immich_hwaccel_device",
    "immich_ml_enabled",
    "infisical_enabled",
    "jellyfin_enabled",
    "jellyfin_hwaccel_backend",
    "jellyfin_hwaccel_device",
    "lidarr_enabled",
    "loki_enabled",
    "n8n_enabled",
    "n8n_sandbox_enabled",
    "navidrome_enabled",
    "netbird_enabled",
    "netbox_enabled",
    "nextcloud_cron_enabled",
    "nextcloud_enabled",
    "nextcloud_imaginary_enabled",
    "nextcloud_oidc_enabled",
    "nextcloud_push_enabled",
    "ntfy_enabled",
    "obsidian_enabled",
    "prometheus_enabled",
    "prowlarr_enabled",
    "pyroscope_enabled",
    "qbittorrent_enabled",
    "qbittorrent_ingress_ip",
    "qbittorrent_macvlan_ip",
    "qbittorrent_use_macvlan",
    "radarr_enabled",
    "recyclarr_enabled",
    "remnawave_enabled",
    "sabnzbd_enabled",
    "searxng_enabled",
    "seerr_enabled",
    "sonarr_enabled",
    "storyteller_enabled",
    "storyteller_hwaccel_backend",
    "storyteller_hwaccel_device",
    "subgen_enabled",
    "subgen_hwaccel_backend",
    "subgen_hwaccel_device",
    "substore_enabled",
    "tempo_enabled",
    "vaultwarden_enabled",
    "whisparr_enabled",
}

# Vault-bound inputs (the role default adds a `| default('', true)` guard).
VAULT_BOUND = {
    "netbird_api_token",
    "substore_backend_path",
    "traefik_dynamic_routers",
}

# Control-node tooling (the ansible-vault password path), never a knob.
TOOLING = {
    "helper_ansible_vault_bin",
    "helper_vault_password_file",
}

# Role-internal constants and fixed per-container plumbing (ports, paths,
# image tags, usernames) that are not part of the per-host surface.
INTERNAL = {
    "alloy_otlp_publish",
    "alloy_syslog_publish",
    "alloy_version",
    "alpine_version",
    "amd_gpu_exporter_enabled",
    "amd_gpu_exporter_version",
    "ansible_service_gid",
    "ansible_service_uid",
    "apprise_version",
    "arcane_oidc_role_mappings",
    "arcane_version",
    "arr_4k_instances",
    "audiobookshelf_version",
    "authentik_oidc_catalog",
    "authentik_sso_apps",
    "authentik_version",
    "backup_dumps_dir",
    "backup_needs_staging",
    "backup_root",
    "backup_schedule_time",
    "backup_sqlite_helper",
    "backup_staging_dir",
    "backup_work_dir",
    "bazarr_version",
    "bindery_instances",
    "bindery_version",
    "borgmatic_check_archives_frequency",
    "borgmatic_check_data_frequency",
    "borgmatic_repo_configured",
    "borgmatic_version",
    "borgui_api_archive_template",
    "borgui_api_base_url",
    "borgui_api_plan_name",
    "borgui_api_repo_compression",
    "borgui_api_repo_encryption",
    "borgui_api_run_after_configure",
    "borgui_api_timezone",
    "borgui_subdomain",
    "borgui_version",
    "calibre_web_automated_version",
    "cleanuparr_version",
    "collabora_aliasgroups",
    "collabora_version",
    "crowdsec_metrics_listen_addr",
    "crowdsec_version",
    "default_app_config_root",
    "dispatcharr_version",
    "docker_daemon_managed",
    "docker_network_backend_subnet",
    "docker_network_egress_subnet",
    "docker_network_hms_subnet",
    "docker_network_ingress_subnet",
    "dockhand_version",
    "downloads_storage_root",
    "feishin_version",
    "flaresolverr_version",
    "gitlab_version",
    "grafana_correlation_enabled",
    "grafana_correlation_label",
    "grafana_dashboards",
    "grafana_dashboards_default",
    "grafana_dashboards_overrides",
    "grafana_version",
    "hash_password_image",
    "hash_password_version",
    "homarr_subdomain",
    "homarr_version",
    "imaginary_version",
    "immich_ml_version",
    "immich_postgres_version",
    "immich_server_version",
    "immich_valkey_version",
    "infisical_redis_version",
    "infisical_version",
    "jellyfin_version",
    "lidarr_version",
    "loki_publish_addr",
    "loki_retention",
    "loki_version",
    "media_storage_root",
    "n8n_sandbox_version",
    "n8n_version",
    "navidrome_version",
    "netbird_discovery_groups",
    "netbird_dns_manage",
    "netbird_ipv6_forwarding",
    "netbird_manage_sysctl",
    "netbird_targets_dir",
    "netbird_version",
    "netbox_version",
    "nextcloud_version",
    "nextcloud_whiteboard_enabled",
    "node_exporter_enabled",
    "notify_push_version",
    "ntfy_version",
    "nvidia_gpu_exporter_enabled",
    "nvidia_gpu_exporter_version",
    "observability_enabled",
    "obsidian_version",
    "postgres_apps",
    "postgres_max_connections",
    "postgres_shared_buffers",
    "postgres_version",
    "prometheus_retention",
    "prometheus_version",
    "prowlarr_version",
    "pyroscope_retention",
    "pyroscope_version",
    "qbittorrent_migration_version",
    "qbittorrent_version",
    "radarr_version",
    "recyclarr_version",
    "registry_mirror_ghcr",
    "remnawave_api_token_expires_days",
    "remnawave_api_token_name",
    "remnawave_cert_container_dir",
    "remnawave_cert_root",
    "remnawave_certbot_dir",
    "remnawave_certbot_version",
    "remnawave_db_version",
    "remnawave_hy2_enabled",
    "remnawave_initial_user_expire_at",
    "remnawave_profile_name",
    "remnawave_stock_profile_uuid",
    "remnawave_subscription_page_version",
    "remnawave_valkey_version",
    "remnawave_version",
    "sabnzbd_local_ranges",
    "sabnzbd_version",
    "searxng_version",
    "seerr_version",
    "socket_proxy_version",
    "sonarr_version",
    "sqlite_version",
    "storyteller_cuda_variant",
    "storyteller_registry",
    "storyteller_version",
    "subgen_version",
    "substore_version",
    "tempo_version",
    "traefik_acme_ca_servers",
    "traefik_acme_env",
    "traefik_api_password_hash",
    "traefik_crowdsec_plugin_module",
    "traefik_crowdsec_plugin_registry",
    "traefik_crowdsec_plugin_url",
    "traefik_crowdsec_plugin_version",
    "traefik_log_level",
    "traefik_plugin_cache_dir",
    "traefik_plugin_src_dir",
    "traefik_tracing_enabled",
    "traefik_tracing_endpoint",
    "traefik_tracing_sample_rate",
    "traefik_version",
    "valkey_version",
    "vaultwarden_version",
    "whisparr_version",
    "whiteboard_version",
}

KEY_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")
CKEY_RE = re.compile(r"^#\s*([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")


def scan(path: str) -> tuple[set, set]:
    """Return (active keys, commented keys) at the top level of the file."""
    active: set = set()
    commented: set = set()
    try:
        handle = open(path, encoding="utf-8")
    except OSError:
        return active, commented
    with handle:
        for line in handle:
            if (m := KEY_RE.match(line)):
                active.add(m.group(1))
            elif (m := CKEY_RE.match(line)):
                commented.add(m.group(1))
    return active, commented


def declared_knobs(root: str) -> dict[str, str]:
    knobs: dict[str, str] = {}
    paths = sorted(glob.glob(os.path.join(root, "roles/*/defaults/main.yml")))
    paths += sorted(glob.glob(os.path.join(root, "inventory/group_vars/*/main.yml")))
    for path in paths:
        if path.endswith(".example"):
            continue
        for line in open(path, encoding="utf-8"):
            if (m := KEY_RE.match(line)):
                knobs[m.group(1)] = os.path.relpath(path, root)
    return knobs


CLASSIFIED = REQUIRED | WIRING | DERIVED | VAULT_BOUND | TOOLING | INTERNAL


def main(argv: list[str]) -> int:
    root = argv[1] if len(argv) > 1 else os.getcwd()
    example = os.path.join(root, EXAMPLE)
    if not os.path.isfile(example):
        print(f"ERROR: {example} does not exist", file=sys.stderr)
        return 1
    active, commented = scan(example)
    present = active | commented

    problems: list[str] = []

    # Coverage: every declared knob must be explicitly classified.
    knobs = declared_knobs(root)
    for key, source in sorted(knobs.items()):
        if key not in CLASSIFIED:
            problems.append(
                f"{key}: declared in {source} but unclassified — add it to REQUIRED "
                f"(and the example) or to INTERNAL/DERIVED/WIRING/VAULT_BOUND/TOOLING"
            )

    # Presence: every REQUIRED knob must be in the example.
    for key in sorted(REQUIRED):
        if key not in present:
            problems.append(f"{key}: REQUIRED knob missing from the example")

    # Reverse: no undeclared key in the example.
    for key in sorted(present - set(knobs) - EXTRA):
        problems.append(f"{key}: present in the example but not a declared knob or EXTRA")

    if problems:
        print(f"audit_example_knobs: {len(problems)} problem(s) in {example}:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"audit_example_knobs: OK ({len(knobs)} declared knobs classified, "
          f"{len(REQUIRED)} required in the example)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
