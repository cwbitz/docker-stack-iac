#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

python_bin="${PYTHON:-}"
if [ -z "$python_bin" ]; then
  for candidate in python3 python; do
    if "$candidate" -c 'import yaml' >/dev/null 2>&1; then
      python_bin="$candidate"
      break
    fi
  done
fi
if [ -z "$python_bin" ]; then
  shebang="$(head -1 "$(command -v ansible-playbook 2>/dev/null)" 2>/dev/null | sed -n 's/^#!//p')"
  shebang="${shebang%% *}"
  case "$shebang" in
    *python*) python_bin="$shebang" ;;
  esac
fi
if [ -z "$python_bin" ]; then
  echo "ERROR: no Python with PyYAML found; set PYTHON=<path>." >&2
  exit 1
fi

usage() {
  cat >&2 <<'EOF'
usage: scripts/apps/iptv.sh <metadata|health|stream-health|countries|playlists|audit-overrides|routing> [options]

  metadata        rebuild every provider's metadata.yml (EPG_SITES=<id,id> optional)
  health          record one DNS confirmation per stream host (CONFIRMATIONS=3),
                  then probe the catalog streams; PROBE=0 skips the stream probe
  stream-health   probe the catalog streams only; writes <provider>/stream-health.yml
                  (TIMEOUT=8, WORKERS=16, LIMIT=<channels>, MAX_SECONDS=<run>,
                  ALL_STREAMS=1 probes every URL instead of each primary)
  countries       audit every source of every channel per country, A to Z, into
                  <provider>/countries/<CC>.yml + index.yml (COUNTRIES=US,DE,
                  TIMEOUT=8, WORKERS=16, MAX_SECONDS=<per-country run>,
                  INSECURE=1); reports dead channels, language mismatches and
                  duplicate names, changes nothing
  playlists       regenerate every provider's playlists + EPG list
  audit-overrides validate every stream pin against metadata.yml (PROBE=1 optional,
                  the probe applies referers.yml and TIMEOUT=<seconds>)
  routing         generate honk routing fragments (DEFAULTS=<path>; RESOLVE=1 or
                  RESOLVE_ALL=1 to probe redirects; SHARED_GROUP=<name> is the group
                  for hosts shared by several countries, default IPTV;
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
generated="$repo_root/.cache/iptv/$host"

run_stream_health() {
  local dir="$1" provider="$2"
  local probe_args=(
    --metadata "$dir/metadata.yml"
    --report "$dir/stream-health.yml"
    --referer-map "$cfg/nginx-iptv/referers.yml"
  )
  if [ -n "${TIMEOUT:-}" ]; then probe_args+=(--timeout "$TIMEOUT"); fi
  if [ -n "${WORKERS:-}" ]; then probe_args+=(--workers "$WORKERS"); fi
  if [ -n "${MAX_SECONDS:-}" ]; then probe_args+=(--max-seconds "$MAX_SECONDS"); fi
  if [ -n "${LIMIT:-}" ]; then probe_args+=(--limit "$LIMIT"); fi
  if [ "${ALL_STREAMS:-0}" = "1" ]; then probe_args+=(--all-streams); fi
  if [ "${INSECURE:-0}" = "1" ]; then probe_args+=(--insecure); fi
  echo "[iptv] stream-health: $provider"
  "$python_bin" scripts/audit_iptv_streams.py "${probe_args[@]}"
}

case "$command" in
  metadata)
    mapfile -t providers < <("$python_bin" - "$root/sources.yml" <<'PY'
import sys
import yaml

manifest = yaml.safe_load(open(sys.argv[1], encoding="utf-8")) or {}
for provider in manifest.get("providers") or []:
    if provider.get("playlist"):
        print(provider["name"])
PY
)
    for provider in "${providers[@]}"; do
      echo "[iptv] metadata: $provider"
      mkdir -p "$generated/$provider"
      args=(--sources "$root/sources.yml" --provider "$provider"
            --out "$generated/$provider/metadata.yml")
      [ -n "${EPG_SITES:-}" ] && args+=(--epg-sites "$EPG_SITES")
      "$python_bin" scripts/generate_iptv_metadata.py "${args[@]}"
    done
    ;;
  health)
    for dir in "$generated"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] health: $provider"
      args=()
      [ -n "${CONFIRMATIONS:-}" ] && args+=(--confirmations "$CONFIRMATIONS")
      "$python_bin" scripts/audit_iptv_hosts.py \
        --metadata "$dir/metadata.yml" \
        --state "$dir/host-health.yml" \
        --dead-out "$dir/dead-hosts.txt" "${args[@]}"
      if [ "${PROBE:-1}" != "0" ]; then
        run_stream_health "$dir" "$provider"
      fi
    done
    ;;
  stream-health)
    for dir in "$generated"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      run_stream_health "$dir" "$provider"
    done
    ;;
  countries)
    for dir in "$generated"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      echo "[iptv] countries: $provider"
      args=()
      [ -n "${COUNTRIES:-}" ] && args+=(--country "$COUNTRIES")
      [ -n "${TIMEOUT:-}" ] && args+=(--timeout "$TIMEOUT")
      [ -n "${WORKERS:-}" ] && args+=(--workers "$WORKERS")
      [ -n "${MAX_SECONDS:-}" ] && args+=(--max-seconds "$MAX_SECONDS")
      [ "${INSECURE:-0}" = "1" ] && args+=(--insecure)
      "$python_bin" scripts/audit_iptv_countries.py \
        --metadata "$dir/metadata.yml" \
        --out-dir "$dir/countries" \
        --referer-map "$cfg/nginx-iptv/referers.yml" "${args[@]}"
    done
    ;;
  playlists)
    for dir in "$generated"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      [ -f "$root/$provider/playlist-policy.yml" ] || continue
      echo "[iptv] playlists: $provider"
      mkdir -p "$generated/epg"
      args=()
      [ "${OVERRIDES_STRICT:-1}" = "0" ] && args+=(--no-stream-overrides-strict)
      [ -f "$dir/stream-overrides-audit.yml" ] && \
        args+=(--overrides-audit "$dir/stream-overrides-audit.yml")
      [ -f "$dir/stream-health.yml" ] && \
        args+=(--stream-health "$dir/stream-health.yml")
      "$python_bin" scripts/build_iptv_playlists.py \
        --metadata "$dir/metadata.yml" \
        --policy "$root/$provider/playlist-policy.yml" \
        --out-dir "$dir" \
        --epg-out "$generated/epg/channels.yml" \
        --referer-map "$cfg/nginx-iptv/referers.yml" \
        --dead-hosts "$dir/dead-hosts.txt" \
        --stream-overrides "$root/$provider/stream-overrides.yml" "${args[@]}"
    done
    ;;
  audit-overrides)
    for dir in "$generated"/*/; do
      [ -f "$dir/metadata.yml" ] || continue
      provider="$(basename "$dir")"
      [ -f "$root/$provider/stream-overrides.yml" ] || continue
      echo "[iptv] audit-overrides: $provider"
      args=()
      [ "${PROBE:-0}" = "1" ] && args+=(--probe)
      [ "${FAIL_EXPIRED:-0}" = "1" ] && args+=(--fail-expired)
      [ -n "${TIMEOUT:-}" ] && args+=(--probe-timeout "$TIMEOUT")
      [ "${INSECURE:-0}" = "1" ] && args+=(--insecure)
      "$python_bin" scripts/audit_iptv_overrides.py \
        --metadata "$dir/metadata.yml" \
        --overrides "$root/$provider/stream-overrides.yml" \
        --referer-map "$cfg/nginx-iptv/referers.yml" \
        --report "$dir/stream-overrides-audit.yml" "${args[@]}"
    done
    ;;
  routing)
    : "${DEFAULTS:?set DEFAULTS=<path to the openwrt 00-default-routing.dae>}"
    shared_group="${SHARED_GROUP:-IPTV}"
    providers=()
    for dir in "$generated"/*/; do
      [ -f "$dir/metadata.yml" ] && providers+=("$(basename "$dir")")
    done
    if [ "${#providers[@]}" -eq 0 ]; then
      echo "ERROR: no metadata in $generated; run scripts/apps/iptv.sh metadata first." >&2
      exit 1
    fi
    for provider in "${providers[@]}"; do
      dir="$generated/$provider/"
      echo "[iptv] routing: $provider"
      args=()
      exclude="${EXCLUDE_HOSTS:-$root/honk/iptv-routing-exclude.txt}"
      [ -f "$exclude" ] && args+=(--exclude-hosts "$exclude")
      shared_hosts="$root/honk/iptv-shared-hosts.txt"
      direct_hosts="$root/honk/iptv-direct-hosts.txt"
      group_hosts="$root/honk/iptv-group-hosts.txt"
      guide_hosts="$root/honk/iptv-guide-hosts.txt"
      args+=(--shared-group "$shared_group")
      [ -f "$shared_hosts" ] && args+=(--shared-hosts "$shared_hosts")
      [ -f "$direct_hosts" ] && args+=(--direct-hosts "$direct_hosts")
      [ -f "$group_hosts" ] && args+=(--group-hosts "$group_hosts")
      [ -f "$guide_hosts" ] && args+=(--guide-hosts "$guide_hosts")
      [ -n "${RESOLVE_ALL:-}" ] && args+=(--resolve-all-urls)
      [ -n "${RESOLVE:-}" ] && args+=(--resolve)
      args+=(--others-groups "${OTHERS_GROUPS:-EG,IL,MD,MY,NG,PH,SG,TW,ZA}")
      if [ "${#providers[@]}" -ne 1 ]; then
        echo "ERROR: --split-groups writes fixed 20-iptv-*-routing.dae names; use one provider." >&2
        exit 1
      fi
      "$python_bin" scripts/build_iptv_routing.py \
        --metadata "$dir/metadata.yml" \
        --defaults "$DEFAULTS" \
        --out "$root/honk/20-iptv-routing.dae" --major-minor "${args[@]}"
    done
    ;;
  *)
    usage
    ;;
esac
