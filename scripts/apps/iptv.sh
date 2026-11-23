#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

usage() {
  cat >&2 <<'EOF'
usage: scripts/apps/iptv.sh <metadata|playlists|routing> [options]

  metadata    rebuild every provider's metadata.yml (EPG_SITES=<id,id> optional)
  playlists   regenerate every provider's playlists + EPG list
  routing     generate honk routing fragments (DEFAULTS=<path>, RESOLVE=1 optional)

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
  playlists)
    for dir in "$root"/*/; do
      [ -f "$dir/playlist-policy.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] playlists: $provider"
      python3 scripts/build_iptv_playlists.py \
        --metadata "$dir/metadata.yml" \
        --policy "$dir/playlist-policy.yml" \
        --out-dir "$dir" \
        --epg-out "$cfg/epg/channels.yml" \
        --referer-map "$cfg/nginx-iptv/referers.yml" \
        --stream-overrides "$dir/stream-overrides.yml"
    done
    ;;
  routing)
    : "${DEFAULTS:?set DEFAULTS=<path to the openwrt 00-default-routing.dae>}"
    for dir in "$root"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] routing: $provider"
      args=()
      exclude="${EXCLUDE_HOSTS:-$root/honk/iptv-routing-exclude.txt}"
      [ -f "$exclude" ] && args+=(--exclude-hosts "$exclude")
      [ -n "${RESOLVE:-}" ] && args+=(--resolve)
      python3 scripts/build_iptv_routing.py \
        --metadata "$dir/metadata.yml" \
        --defaults "$DEFAULTS" \
        --out "$root/honk/22-iptv-routing-$provider.dae" "${args[@]}"
    done
    ;;
  *)
    usage
    ;;
esac
