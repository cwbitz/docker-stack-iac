#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

usage() {
  cat >&2 <<'EOF'
usage: scripts/apps/iptv.sh <metadata|health|playlists|audit-overrides|routing> [options]

  metadata        rebuild every provider's metadata.yml (EPG_SITES=<id,id> optional)
  health          record one DNS confirmation per stream host; CONFIRMATIONS=3
  playlists       regenerate every provider's playlists + EPG list
  audit-overrides validate every stream pin against metadata.yml (PROBE=1 optional)
  routing         generate honk routing fragments (DEFAULTS=<path>; RESOLVE=1 or
                  RESOLVE_ALL=1 to probe redirects; SHARED_GROUP=<name> is the group for
                  hosts shared by several countries, default IPTV;
                  honk/iptv-shared-hosts.txt pins extra hosts and *.suffix families
                  to it; honk/iptv-direct-hosts.txt pins hosts that must stay direct)

OVERRIDES_STRICT=0 makes `playlists` skip an unresolvable pin instead of failing.
HOST=<name> selects the host; a single-host inventory implies it.
EOF
  exit 2
}

[ $# -ge 1 ] || usage
command="$1"; shift

host="${HOST:-}"
if [ -z "$host" ]; then
  host="$(ansible-inventory -i inventory/hosts.yml --list 2>/dev/null \
    | python3 -c 'import json,sys; h=list(json.load(sys.stdin).get("_meta",{}).get("hostvars",{}) or {}); print(h[0] if len(h)==1 else "")')"
fi
if [ -z "$host" ]; then
  echo "ERROR: cannot determine the host (several hosts in the inventory); set HOST=<name>." >&2
  exit 1
fi

cfg="inventory/host_vars/$host/.config"
root="$cfg/dispatcharr"

case "$command" in
  metadata)
    for dir in "$root"/*/; do
      [ -d "$dir" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] metadata: $provider"
      args=()
      [ -n "${EPG_SITES:-}" ] && args+=(--epg-sites "$EPG_SITES")
      python3 scripts/fetch_iptv_metadata.py "${args[@]}" --out "$dir/metadata.yml"
    done
    ;;
  health)
    for dir in "$root"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] health: $provider"
      args=()
      [ -n "${CONFIRMATIONS:-}" ] && args+=(--confirmations "$CONFIRMATIONS")
      python3 scripts/audit_iptv_hosts.py \
        --metadata "$dir/metadata.yml" \
        --state "$dir/host-health.yml" \
        --dead-out "$dir/dead-hosts.txt" "${args[@]}"
    done
    ;;
  playlists)
    for dir in "$root"/*/; do
      [ -f "$dir/playlist-policy.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] playlists: $provider"
      args=()
      [ "${OVERRIDES_STRICT:-1}" = "0" ] && args+=(--no-stream-overrides-strict)
      [ -f "$dir/stream-overrides-audit.yml" ] && \
        args+=(--overrides-audit "$dir/stream-overrides-audit.yml")
      python3 scripts/build_iptv_playlists.py \
        --metadata "$dir/metadata.yml" \
        --policy "$dir/playlist-policy.yml" \
        --out-dir "$dir" \
        --epg-out "$cfg/epg/channels.yml" \
        --referer-map "$cfg/nginx-iptv/referers.yml" \
        --dead-hosts "$dir/dead-hosts.txt" \
        --stream-overrides "$dir/stream-overrides.yml" "${args[@]}"
    done
    ;;
  audit-overrides)
    for dir in "$root"/*/; do
      [ -f "$dir/stream-overrides.yml" ] || continue
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] audit-overrides: $provider"
      args=()
      [ "${PROBE:-0}" = "1" ] && args+=(--probe)
      [ "${FAIL_EXPIRED:-0}" = "1" ] && args+=(--fail-expired)
      python3 scripts/audit_iptv_overrides.py \
        --metadata "$dir/metadata.yml" \
        --overrides "$dir/stream-overrides.yml" \
        --report "$dir/stream-overrides-audit.yml" "${args[@]}"
    done
    ;;
  routing)
    : "${DEFAULTS:?set DEFAULTS=<path to the openwrt 00-default-routing.dae>}"
    shared_group="${SHARED_GROUP:-IPTV}"
    providers=()
    for dir in "$root"/*/; do
      [ -f "$dir/metadata.yml" ] && providers+=("$(basename "$dir")")
    done
    for provider in "${providers[@]}"; do
      dir="$root/$provider/"
      echo "[iptv] routing: $provider"
      args=()
      exclude="${EXCLUDE_HOSTS:-$root/honk/iptv-routing-exclude.txt}"
      [ -f "$exclude" ] && args+=(--exclude-hosts "$exclude")
      shared_hosts="$root/honk/iptv-shared-hosts.txt"
      direct_hosts="$root/honk/iptv-direct-hosts.txt"
      args+=(--shared-group "$shared_group")
      [ -f "$shared_hosts" ] && args+=(--shared-hosts "$shared_hosts")
      [ -f "$direct_hosts" ] && args+=(--direct-hosts "$direct_hosts")
      [ -n "${RESOLVE_ALL:-}" ] && args+=(--resolve-all-urls)
      [ -n "${RESOLVE:-}" ] && args+=(--resolve)
      if [ "${#providers[@]}" -eq 1 ]; then
        out="$root/honk/22-iptv-routing.dae"
      else
        out="$root/honk/22-iptv-routing-$provider.dae"
      fi
      python3 scripts/build_iptv_routing.py \
        --metadata "$dir/metadata.yml" \
        --defaults "$DEFAULTS" \
        --out "$out" "${args[@]}"
    done
    ;;
  *)
    usage
    ;;
esac
