#!/usr/bin/env bash
# Run one IDS log backend through the benchmark and record the numbers.
#
#   ./run.sh <backend> [minutes]
#
# Backends: loki elasticsearch opensearch victorialogs quickwit graylog openobserve
# Environment: RESET=1 wipes the backend volumes before starting.
set -euo pipefail

backend="${1:-}"
minutes="${2:-30}"

if [ -z "$backend" ]; then
  echo "usage: $0 <loki|elasticsearch|opensearch|victorialogs|quickwit|graylog|openobserve> [minutes]" >&2
  exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")"
case "$backend" in
  loki|elasticsearch|opensearch|victorialogs|quickwit|graylog|openobserve) ;;
  *) echo "unknown backend: $backend" >&2; exit 2 ;;
esac

env_file=".cache/bench.env"
mkdir -p .cache results
if [ ! -f "$env_file" ]; then
  cp .env.example "$env_file"
  # Graylog only accepts the SHA-256 form of its root password.
  printf 'GRAYLOG_ROOT_PASSWORD_SHA2=%s\n' \
    "$(printf '%s' "${GRAYLOG_ROOT_PASSWORD:-idsbench-admin}" | sha256sum | cut -d' ' -f1)" \
    >> "$env_file"
  echo "created $env_file from .env.example"
fi
# shellcheck disable=SC1091
set -a; . "$env_file"; set +a
export BENCH_BACKEND="$backend"
case "$backend" in
  opensearch) export GF_INSTALL_PLUGINS="grafana-opensearch-datasource" ;;
  victorialogs) export GF_INSTALL_PLUGINS="victoriametrics-logs-datasource" ;;
  *) export GF_INSTALL_PLUGINS="" ;;
esac

compose=(docker compose --profile "$backend")

# Every run starts from empty volumes: a leftover index would inflate the
# indexed count, and a leftover EVE file would be re-indexed. Tear down every
# profile (a running container from a previous run pins the shared eve volume,
# which makes `down -v` a no-op).
running=$(docker ps -aq --filter label=com.docker.compose.project=idsbench || true)
if [ -n "$running" ]; then
  docker rm -f $running >/dev/null 2>&1 || true
fi
# Drop only this run's corpus and backend volumes; other backends' data stays
# available for inspection.
docker volume rm -f idsbench_eve >/dev/null 2>&1 || true
"${compose[@]}" down -v --remove-orphans >/dev/null 2>&1 || true

# The corpus volume is shared by every profile, so a second run would otherwise
# index the previous backend's EVE stream on top of the new one.
"${compose[@]}" rm -sf generator >/dev/null 2>&1 || true
docker volume rm -f idsbench_eve >/dev/null 2>&1 || true
rm -f results/generated.json

ready() {
  local url="$1"
  for _ in $(seq 1 90); do
    if curl -fsS --max-time 3 "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  echo "backend did not become ready: $url" >&2
  "${compose[@]}" ps
  return 1
}

setup_quickwit() {
  local api="http://127.0.0.1:7280"
  if curl -fsS --max-time 5 "$api/api/v1/indexes/suricata" >/dev/null 2>&1; then
    return 0
  fi
  curl -fsS --max-time 10 -XPOST -H 'Content-Type: application/json' \
    --data @quickwit/suricata-index.json "$api/api/v1/indexes" >/dev/null
}

setup_graylog() {
  local api="http://127.0.0.1:${GRAYLOG_HTTP_PORT:-9000}"
  local auth="${GRAYLOG_ROOT_USER:-admin}:${GRAYLOG_ROOT_PASSWORD:-idsbench-admin}"
  if curl -fsS --max-time 5 -u "$auth" "$api/api/system/inputs" | grep -q 'GELFHttpInput'; then
    return 0
  fi
  curl -fsS --max-time 10 -u "$auth" -H "X-Requested-By: bench" -XPOST -H 'Content-Type: application/json' \
    --data '{"title":"gelf-http","type":"org.graylog2.inputs.gelf.http.GELFHttpInput","global":true,"configuration":{"bind_address":"0.0.0.0","port":12201,"recv_buffer_size":262144,"decompress_size_limit":8388608,"idle_writer_timeout":60,"max_chunk_size":65536,"override_source":null,"tls_enable":false}}' \
    "$api/api/system/inputs" >/dev/null
}

setup_openobserve() {
  local api="http://127.0.0.1:5080"
  local cred="${OO_ROOT_USER}:${OO_ROOT_PASSWORD}"
  curl -fsS --max-time 10 -u "$cred" -XPOST \
    -H 'Content-Type: application/json' \
    --data '{"stream_name":"suricata","stream_type":"logs"}' \
    "$api/api/default/streams" >/dev/null 2>&1 || true
}

echo "== starting $backend"
"${compose[@]}" up -d

case "$backend" in
  loki)          ready "http://127.0.0.1:3100/ready" ;;
  elasticsearch) ready "http://127.0.0.1:9200/_cluster/health" ;;
  opensearch)    ready "http://127.0.0.1:9201/_cluster/health" ;;
  victorialogs)  ready "http://127.0.0.1:9428/health" ;;
  quickwit)      ready "http://127.0.0.1:7280/health/livez"; setup_quickwit ;;
  graylog)       ready "http://127.0.0.1:${GRAYLOG_HTTP_PORT:-9000}/api/system/lbstatus"; setup_graylog ;;
  openobserve)   ready "http://127.0.0.1:5080/healthz"; setup_openobserve ;;
esac

echo "== generating for ${minutes}m at ${BENCH_EPS} eps"
"${compose[@]}" up -d generator
for remaining in $(seq "$minutes" -1 1); do
  printf '\r  %2d min left ' "$remaining"
  sleep 60
done
echo
"${compose[@]}" stop generator >/dev/null

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
cp results/generated.json "results/generated-${backend}-${stamp}.json"

echo "== measuring"
python3 measure.py --backend "$backend" --generated results/generated.json

echo
echo "the stack is left running for inspection:"
echo "  docker compose --profile $backend down        # keep volumes"
echo "  docker compose --profile $backend down -v     # drop volumes"
