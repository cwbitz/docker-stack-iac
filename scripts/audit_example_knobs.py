#!/usr/bin/env python3
"""Audit inventory/host_vars/example/main.yml against the project's knobs.

The example is the redacted template ``make prep`` copies for a new host. It
is the COMPLETE per-host operator surface: every user knob appears as an ACTIVE
entry carrying its default value (an empty value is an optional knob), so the
rendered host file shows the whole surface at a glance. Knobs classified below as
WIRING / DERIVED / VAULT_BOUND / INTERNAL / TOOLING are deliberately absent — they
are not per-host input.

* **Coverage** — every variable declared in ``roles/*/defaults/main.yml`` or
  ``inventory/group_vars/*/main.yml`` is explicitly classified below (REQUIRED —
  shown in the example — or WIRING / DERIVED / VAULT_BOUND / INTERNAL / TOOLING).
  A newly declared knob that is not classified fails, so nothing falls through
  silently; promote it to the example when it becomes an operator knob.
* **Presence** — every REQUIRED knob must be present and ACTIVE, and a commented
  key is an error: prose belongs in comments that do not look like a key.
* **Reverse** — every key in the example is either a declared knob or an explicit
  EXTRA (a template value read directly by a play/task), so a typo or a stale key
  fails.

Standard library only (like the other scripts/), so a plain `python3` can run it.

Usage: audit_example_knobs.py [repo root]      # exit 1 with a report on failure
"""
from __future__ import annotations

import glob
import os
import re
import sys

EXAMPLE = "inventory/host_vars/example/main.yml"

REQUIRED = {
"application",
"docker",
"hardware",
"monitoring",
"storage",
"system",
"users",
}

EXTRA = {
    "application",
    "docker",
    "hardware",
    "is_test_host",
    "monitoring",
    "storage",
    "system",
    "users",
}

WIRING = {
    "ansible_core_allow_untested",
    "ansible_core_max_version",
    "ansible_core_min_version",
    "ansible_password",
    "ansible_ssh_common_args",
    "ansible_ssh_private_key_file",
    "ansible_user",
    "ssh_identity",
    "ssh_user",
    "ssh_password",
    "ssh_privkey_file",
    "ssh_become",
    "ssh_common_args",
    "ansible_become",
}

DERIVED = {
    "application_cfg",
    "system_cfg",
    "storage_cfg",
    "docker_cfg",
    "hardware_cfg",
    "gpu_cfg",
    "timezone",
    "mirrors",
    "data_path",
    "media_dir",
    "downloads_dir",
    "app_config_dir",
    "docker_vm_swappiness",
    "docker_networks",
    "macvlan_isolation",
    "domain_name",
    "app_admin_email",
    "acme_email",
    "sso_username",
    "sso_email",
    "grafana_file_provisioning_enable",
    "docker_buildx_package_version",
    "docker_ce_package_version",
    "docker_compose_package_version",
    "docker_containerd_package_version",
    "alloy_enable",
    "apprise_enable",
    "arcane_admin_username",
    "arcane_enable",
    "arcane_oidc_enable",
    "audiobookshelf_enable",
    "audiobookshelf_admin_username",
    "autobrr_admin_username",
    "autobrr_enable",
    "bazarr_enable",
    "bindery_abs_admin_username",
    "bindery_abs_enable",
    "bindery_cwa_admin_username",
    "bindery_cwa_enable",
    "blackbox_exporter_enable",
    "borgui_enable",
    "borgui_oidc_enable",
    "cadvisor_enable",
    "cadvisor_mem_limit",
    "bazarr_admin_username",
    "calibre_web_automated_admin_username",
    "cleanuparr_admin_username",
    "calibre_web_automated_enable",
    "changedetection_enable",
    "cleanuparr_enable",
    "collabora_enable",
    "crowdsec_blocklist_import_enable",
    "crowdsec_enable",
    "crowdsec_web_ui_admin_username",
    "crowdsec_web_ui_enable",
    "crowdsec_web_ui_lookback",
    "crowdsec_web_ui_retention",
    "crowdsec_web_ui_oidc_enable",
    "dispatcharr_api_url",
    "dispatcharr_enable",
    "dispatcharr_mem_limit",
    "dispatcharr_uwsgi_workers",
    "dispatcharr_celery_max_workers",
    "dispatcharr_hwaccel_backend",
    "dispatcharr_max_retries",
    "dispatcharr_stream_startup_timeout",
    "dispatcharr_connection_timeout",
    "dispatcharr_buffering_timeout",
    "dispatcharr_plugins_required",
    "dispatcharr_refresh_on_calendar",
    "docker_network_backend_subnet",
    "docker_network_egress_subnet",
    "docker_network_hms_subnet",
    "docker_network_ingress_subnet",
    "docker_network_macvlan_dns",
    "docker_network_macvlan_gateway",
    "docker_network_macvlan_parent",
    "docker_network_macvlan_subnet",
    "docker_ce_apt_base",
    "docker_registry_mirrors",
    "epg_days",
    "epg_enable",
    "epg_heap_size",
    "epg_max_connections",
    "epg_mem_limit",
    "dockhand_admin_username",
    "dockhand_enable",
    "feishin_enable",
    "flaresolverr_enable",
    "github_proxy",
    "ghcr_registry_mirror",
    "gitlab_enable",
    "gitlab_mem_limit",
    "gitlab_oidc_enable",
    "gitlab_runner_enable",
    "gitlab_registry_mirror",
    "grafana_enable",
    "grafana_oidc_enable",
    "homarr_admin_username",
    "homarr_api_base_url",
    "homarr_catalog",
    "homarr_enable",
    "homarr_oidc_enable",
    "infra_audiobookshelf_oidc_enable",
    "infra_bindery_abs_oidc_enable",
    "infra_bindery_cwa_oidc_enable",
    "infra_borgui_oidc_enable",
    "infra_calibre_web_automated_oidc_enable",
    "infra_immich_oidc_enable",
    "infra_komga_oidc_enable",
    "infra_netbox_oidc_enable",
    "infra_radarr_oidc_enable",
    "hwaccel_backend",
    "hwaccel_enable",
    "opensearch_dashboards_enable",
    "opensearch_dashboards_mem_limit",
    "opensearch_dashboards_refresh_interval_seconds",
    "opensearch_enable",
    "opensearch_heap_size",
    "opensearch_mem_limit",
    "opensearch_ntfy_topic_suricata",
    "fluent_bit_receiver_enable",
    "fluent_bit_receiver_mem_limit",
    "immich_enable",
    "immich_hwaccel_backend",
    "immich_hwaccel_device",
    "jellyfin_admin_username",
    "lidarr_admin_username",
    "prowlarr_admin_username",
    "radarr_admin_username",
    "radarr_4k_admin_username",
    "sonarr_admin_username",
    "sonarr_4k_admin_username",
    "whisparr_admin_username",
    "jellyfin_encoding_hwaccel",
    "immich_ml_enable",
    "infisical_enable",
    "it_tools_enable",
    "jellyfin_enable",
    "jellyfin_hwaccel_backend",
    "jellyfin_hwaccel_device",
    "kapowarr_enable",
    "komga_enable",
    "komga_oidc_enable",
    "lidarr_enable",
    "loki_enable",
    "mdd_sim_gateway_admin_username",
    "mdd_sim_gateway_enable",
    "mdd_sim_gateway_usb_devices",
    "n8n_enable",
    "n8n_sandbox_enable",
    "navidrome_admin_username",
    "navidrome_enable",
    "netbird_enable",
    "netbird_exporter_enable",
    "netbird_exporter_api_url",
    "netbird_management_url",
    "netbox_enable",
    "netbox_oidc_enable",
    "netbox_url",
    "netbox_user_config_dir",
    "shumoku_enable",
    "shumoku_user_config_dir",
    "nextcloud_cron_enable",
    "nextcloud_enable",
    "nextcloud_imaginary_enable",
    "nextcloud_oidc_enable",
    "vaultwarden_oidc_enable",
    "nextcloud_push_enable",
    "ntfy_enable",
    "obsidian_enable",
    "obsidian_mem_limit",
    "prometheus_enable",
    "prometheus_mem_limit",
    "prowlarr_enable",
    "pyroscope_enable",
    "qbittorrent_enable",
    "qbittorrent_ingress_ip",
    "qbittorrent_macvlan_ip",
    "qbittorrent_use_macvlan",
    "qbittorrent_dns",
    "radarr_enable",
    "radarr_oidc_enable",
    "recyclarr_enable",
    "remnawave_enable",
    "sabnzbd_admin_username",
    "sabnzbd_enable",
    "sabnzbd_macvlan_ip",
    "sabnzbd_ingress_ip",
    "sabnzbd_use_macvlan",
    "sabnzbd_dns",
    "searxng_enable",
    "seerr_enable",
    "sonarr_enable",
    "calibre_web_automated_oidc_enable",
    "bindery_cwa_oidc_enable",
    "bindery_abs_oidc_enable",
    "immich_oidc_enable",
    "audiobookshelf_oidc_enable",
    "sshd_cfg",
    "sshd_permit_root_login",
    "sshd_password_authentication",
    "sshd_kbd_interactive_authentication",
    "users_shell",
    "users_sudoers_file",
    "users_root_pam_password",
    "users_admin_pam_password",
    "users_iac_pam_password",
    "data_user",
    "data_puid",
    "data_pgid",
    "storyteller_enable",
    "storyteller_admin_username",
    "storyteller_hwaccel_backend",
    "storyteller_hwaccel_device",
    "subgen_enable",
    "subgen_hwaccel_backend",
    "subgen_hwaccel_device",
    "substore_enable",
    "tempo_enable",
    "vaultwarden_enable",
    "whisparr_enable",
    "traefik_api_username",
    "netbird_ip_forwarding",
    "crowdsec_web_ui_remote_nodes",
    "crowdsec_blocklist_import_preset",
    "crowdsec_blocklist_import_interval",
    "crowdsec_blocklist_import_max_decisions",
    "crowdsec_blocklist_import_batch_size",
    "remnawave_admin_username",
    "prometheus_retention",
    "prometheus_retention_size",
    "prometheus_gomemlimit_ratio",
    "prometheus_publish_addr",
    "loki_publish_addr",
    "alloy_syslog_publish",
    "alloy_otlp_publish",
    "grafana_admin_username",
    "ntfy_admin_username",
    "nextcloud_admin_username",
    "nextcloud_homarr_username",
    "collabora_admin_username",
    "qbittorrent_webui_username",
    "qbittorrent_webui_address",
    "dispatcharr_install_plugins",
    "epg_sites",
    "netbox_admin_username",
    "borgui_backup_cron",
    "borgui_api_username",
    "borgui_api_run_after_configure",
    "traefik_telemetry_enable",
    "traefik_update_check_enable",
    "authentik_telemetry_enable",
    "authentik_update_check_enable",
    "arcane_telemetry_enable",
    "arcane_update_check_enable",
    "homarr_telemetry_enable",
    "crowdsec_telemetry_enable",
    "crowdsec_blocklist_import_telemetry_enable",
    "grafana_telemetry_enable",
    "grafana_update_check_enable",
    "loki_telemetry_enable",
    "tempo_telemetry_enable",
    "pyroscope_telemetry_enable",
    "alloy_telemetry_enable",
    "n8n_telemetry_enable",
    "n8n_update_check_enable",
    "nextcloud_telemetry_enable",
    "nextcloud_update_check_enable",
    "gitlab_telemetry_enable",
    "shumoku_update_check_enable",
    "infisical_telemetry_enable",
    "infisical_update_check_enable",
    "autobrr_update_check_enable",
    "navidrome_telemetry_enable",
    "feishin_telemetry_enable",
    "seerr_update_check_enable",
    "sonarr_telemetry_enable",
    "sonarr_4k_telemetry_enable",
    "radarr_telemetry_enable",
    "radarr_4k_telemetry_enable",
    "lidarr_telemetry_enable",
    "prowlarr_telemetry_enable",
    "whisparr_telemetry_enable",
    "users_admin_pam_salt",
    "users_iac_pam_salt",
}

VAULT_BOUND = {
    "apprise_config_key",
    "grafana_secret_key",
        "substore_backend_path",
}

TOOLING = {
    "docker_auto_upgrade",
    "docker_buildx_version",
    "docker_compose_version",
    "docker_containerd_version",
    "docker_engine_version",
    "helper_ansible_vault_bin",
    "helper_vault_password_file",
}

INTERNAL = {
    "apt_lock_timeout",
    "alloy_user_config_dir",
    "dispatcharr_api_username",
    "traefik_user_config_dir",
    "traefik_macvlan_router_ports",
    "gitlab_user_config_dir",
    "gitlab_settings_file",
    "gitlab_runner_description",
    "gitlab_runner_tag_list",
    "obsidian_user_config_dir",
    "recyclarr_user_config_dir",
    "crowdsec_user_config_dir",
    "infisical_user_config_dir",
    "ntfy_user_config_dir",
    "postgres_user_config_dir",
    "valkey_user_config_dir",
    "loki_user_config_dir",
    "tempo_user_config_dir",
    "pyroscope_user_config_dir",
    "searxng_user_config_dir",
    "vaultwarden_user_config_dir",
    "remnawave_user_config_dir",
    "remnawave_node_secret_var",
    "remnawave_nodes_config",
    "remnawave_subscribers_config",
    "remnawave_squads_config",

    "borgui_user_config_dir",
    "observability_user_config_dir",
    "qbittorrent_user_config_dir",
    "sabnzbd_user_config_dir",
    "jellyfin_user_config_dir",
    "jellyfin_encoding",
    "n8n_user_config_dir",
    "alloy_otlp_publish",
    "alloy_syslog_publish",
    "alloy_version",
    "amd_gpu_exporter_enable",
    "amd_gpu_exporter_version",
    "iac_gid",
    "iac_uid",
    "apprise_version",
    "arcane_oidc_role_mappings",
    "arcane_version",
    "arr_4k_instances",
    "audiobookshelf_version",
    "authentik_forward_auth_token_validity",
    "authentik_oidc_catalog",
    "authentik_sso_apps",
    "authentik_version",
    "autobrr_subdomain",
    "autobrr_version",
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
    "borgui_api_archive_template",
    "borgui_api_base_url",
    "borgui_api_plan_name",
    "borgui_api_repo_compression",
    "borgui_api_repo_encryption",
    "borgui_api_repo_name",
    "borgui_api_repo_path",
    "borgui_api_run_after_configure",
    "borgui_api_timezone",
    "borgui_subdomain",
    "borgui_version",
    "calibre_web_automated_version",
    "changedetection_subdomain",
    "changedetection_version",
    "cleanuparr_version",
    "collabora_aliasgroups",
    "collabora_subdomain",
    "collabora_version",
    "crowdsec_blocklist_import_batch_size",
    "crowdsec_blocklist_import_decision_duration",
    "crowdsec_blocklist_import_interval",
    "crowdsec_blocklist_import_max_decisions",
    "crowdsec_blocklist_import_preset",
    "crowdsec_version",
    "default_app_config_root",
    "dispatcharr_plugins_config_dir",
    "dispatcharr_sources_config",
    "dispatcharr_import_stage",
    "dispatcharr_epg_source_name",
    "dispatcharr_epg_source_url",
    "dispatcharr_epg_source_interval",
    "dispatcharr_version",
    "epg_channels_config",
    "epg_cron",
    "epg_lang",
    "epg_node_options",
    "epg_subdomain",
    "epg_version",
    "docker_daemon_managed",
    "dockhand_version",
    "downloads_storage_root",
    "feishin_version",
    "flaresolverr_version",
    "gitlab_version",
    "grafana_version",
    "hash_password_image",
    "hash_password_version",
    "homarr_subdomain",
    "homarr_version",
    "opensearch_dbip_min_bytes",
    "opensearch_dbip_url",
    "opensearch_dashboards_version",
    "opensearch_geoip_dir",
    "opensearch_suricata_index_prefix",
    "opensearch_ntfy_url_suricata",
    "fluent_bit_version",
    "opensearch_stack_root",
    "opensearch_user_config_dir",
    "opensearch_version",
    "imaginary_version",
    "immich_ml_version",
    "immich_postgres_version",
    "immich_server_version",
    "immich_valkey_version",
    "infisical_redis_version",
    "infisical_version",
    "jellyfin_version",
    "komga_subdomain",
    "komga_version",
    "lidarr_version",
    "loki_publish_addr",
    "loki_version",
    "media_storage_root",
    "mdd_sim_gateway_control_version",
    "mdd_sim_gateway_data_path",
    "mdd_sim_gateway_egress_version",
    "mdd_sim_gateway_engine_version",
    "mdd_sim_gateway_hardware_version",
    "mdd_sim_gateway_subdomain",
    "n8n_sandbox_version",
    "n8n_version",
    "navidrome_version",
            "netbird_version",
    "netbox_version",
    "nextcloud_trusted_domains",
    "nextcloud_version",
    "nextcloud_whiteboard_enable",
    "monitoring_cfg",
    "monitoring_enable",
    "node_exporter_bind_address",
    "node_exporter_cfg",
    "node_exporter_collectors",
    "node_exporter_enable",
    "node_exporter_extra_args",
    "node_exporter_listen",
    "node_exporter_listen_address",
    "node_exporter_port",
    "notify_push_version",
    "ntfy_version",
    "nvidia_gpu_exporter_backend",
    "nvidia_gpu_exporter_enable",
    "nvidia_gpu_exporter_version",
    "observability_enable",
    "obsidian_version",
    "postgres_apps",
    "postgres_version",
    "prometheus_retention",
    "prometheus_version",
    "prowlarr_version",
    "pyroscope_version",
    "qbittorrent_migration_version",
    "qbittorrent_version",
    "radarr_version",
    "recyclarr_version",
    "remnawave_acme_email",
    "remnawave_api_token_expires_days",
    "remnawave_api_token_name",
    "remnawave_cert_container_dir",
    "remnawave_cert_root",
    "remnawave_certbot_dir",
    "remnawave_db_version",
    "remnawave_hy2_enable",
    "remnawave_subscriber_expire_at",
    "remnawave_profile_name",
    "remnawave_reality_port",
    "remnawave_reality_server_name",
    "remnawave_reality_shortid_count",
    "remnawave_reality_min_client_ver",
    "remnawave_hy2_port",
    "remnawave_hy2_server_name",
    "remnawave_hy2_obfs_enable",
    "remnawave_hy2_obfs_packet_size",
    "remnawave_stock_profile_uuid",
    "remnawave_subdomain",
    "remnawave_subscription_page_version",
    "remnawave_subscription_subdomain",
    "remnawave_valkey_version",
    "remnawave_version",
    "sabnzbd_local_ranges",
    "sabnzbd_version",
    "searxng_version",
    "seerr_version",
    "shumoku_subdomain",
    "sonarr_version",
    "sqlite_version",
    "sso_identity",
    "storyteller_cuda_variant",
    "storyteller_registry",
    "storyteller_version",
    "subgen_version",
    "substore_version",
    "tempo_version",
    "crowdsec_plugin_enable",
    "traefik_api_password_hash",
    "traefik_crowdsec_plugin_module",
    "traefik_crowdsec_plugin_registry",
    "traefik_crowdsec_plugin_url",
    "traefik_crowdsec_plugin_version",
    "traefik_plugin_cache_dir",
    "traefik_plugin_src_dir",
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


def schema_keys(root):
    """Return the top-level keys of operator_knob_schema (stdlib only)."""
    path = os.path.join(root, "inventory/knob_schema.yml")
    if not os.path.isfile(path):
        return set()
    keys = set()
    in_schema = False
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if line.startswith("operator_knob_schema:"):
                in_schema = True
                continue
            if not in_schema:
                continue
            if line.strip() and not line[0].isspace():
                break
            match = re.match(r"^  ([A-Za-z_][A-Za-z0-9_]*):", line)
            if match:
                keys.add(match.group(1))
    return keys


def example_top_keys(path):
    keys = set()
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):", line)
            if match:
                keys.add(match.group(1))
    return keys


def main(argv: list[str]) -> int:
    root = argv[1] if len(argv) > 1 else os.getcwd()
    example = os.path.join(root, EXAMPLE)
    if not os.path.isfile(example):
        print(f"ERROR: {example} does not exist", file=sys.stderr)
        return 1
    active, commented = scan(example)

    problems: list[str] = []
    schema = schema_keys(root)
    example_top = example_top_keys(example)
    for key in sorted(example_top - schema):
        problems.append(f"{key}: present in the example but missing from inventory/knob_schema.yml")
    for key in sorted(schema - example_top):
        problems.append(f"{key}: in inventory/knob_schema.yml but not the example")

    knobs = declared_knobs(root)
    for key, source in sorted(knobs.items()):
        if key not in CLASSIFIED:
            problems.append(
                f"{key}: declared in {source} but unclassified — add it to REQUIRED "
                f"(and the example) or to INTERNAL/DERIVED/WIRING/VAULT_BOUND/TOOLING"
            )

    for key in sorted(REQUIRED):
        if key not in active:
            problems.append(f"{key}: REQUIRED knob missing (or commented) in the example")

    for key in sorted(commented):
        problems.append(
            f"{key}: commented key in the example — make it active or drop it"
        )

    for key in sorted(active - set(knobs) - EXTRA):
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
