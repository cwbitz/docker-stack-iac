#!/usr/bin/env bash
# Start one backend's UI against the data a previous run left behind.
#
#   ./view.sh <backend> [grafana-port]
#
# No generator is started, so the dataset stays frozen for inspection.
set -euo pipefail

backend="${1:-}"
port="${2:-33000}"
if [ -z "$backend" ]; then
  echo "usage: $0 <loki|elasticsearch|opensearch|victorialogs|quickwit|graylog|openobserve> [grafana-port]" >&2
  exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")"
env_file=".cache/bench.env"
if [ ! -f "$env_file" ]; then
  echo "$env_file is missing; run ./run.sh once first" >&2
  exit 1
fi
# shellcheck disable=SC1090
set -a; . "$env_file"; set +a
export BENCH_BACKEND="$backend"
case "$backend" in
  opensearch) export GF_INSTALL_PLUGINS="grafana-opensearch-datasource" ;;
  victorialogs) export GF_INSTALL_PLUGINS="victoriametrics-logs-datasource" ;;
  *) export GF_INSTALL_PLUGINS="" ;;
esac
export GRAFANA_PORT="$port"

case "$backend" in
  loki)          services=(loki grafana) ;;
  elasticsearch) services=(elasticsearch grafana) ;;
  opensearch)    services=(opensearch opensearch-dashboards grafana) ;;
  victorialogs)  services=(victorialogs grafana) ;;
  quickwit)      services=(quickwit) ;;
  graylog)       services=(mongo opensearch graylog) ;;
  openobserve)   services=(openobserve) ;;
  *) echo "unknown backend: $backend" >&2; exit 2 ;;
esac

docker compose --profile "$backend" up -d "${services[@]}" >/dev/null

case "$backend" in
  loki|elasticsearch|opensearch|victorialogs)
    echo "Grafana:  http://127.0.0.1:${port}/  (anonymous admin)"
    [ "$backend" = opensearch ] && echo "Dashboards: http://127.0.0.1:5601/"
    ;;
  quickwit)    echo "Quickwit UI: http://127.0.0.1:7280/  (index: suricata)" ;;
  graylog)     echo "Graylog:  http://127.0.0.1:${GRAYLOG_HTTP_PORT:-9000}/  (${GRAYLOG_ROOT_USER}/${GRAYLOG_ROOT_PASSWORD})" ;;
  openobserve) echo "OpenObserve: http://127.0.0.1:5080/  (${OO_ROOT_USER}/${OO_ROOT_PASSWORD})" ;;
esac
