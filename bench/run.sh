#!/usr/bin/env bash
# Bring the OpenSearch + OpenSearch Dashboards IDS stack up and load it with the
# synthetic corpus. Usage: ./run.sh [minutes]
set -euo pipefail

minutes="${1:-3}"
cd "$(dirname "${BASH_SOURCE[0]}")"

env_file=".cache/bench.env"
if [ ! -f "$env_file" ]; then
  mkdir -p .cache results
  cp .env.example "$env_file"
fi
# shellcheck disable=SC1090
set -a; . "$env_file"; set +a

mkdir -p results
# Fresh corpus and index for this run.
running=$(docker ps -aq --filter label=com.docker.compose.project=idssoc || true)
if [ -n "$running" ]; then
  docker rm -f $running >/dev/null 2>&1 || true
fi
docker volume rm -f idssoc_alerts idssoc_os_data >/dev/null 2>&1 || true

docker compose up -d

ready() {
  for _ in $(seq 1 120); do
    if curl -fsS --max-time 3 "$1" >/dev/null 2>&1; then return 0; fi
    sleep 2
  done
  echo "did not become ready: $1" >&2
  docker compose ps
  return 1
}

ready "http://127.0.0.1:9200/_cluster/health"
ready "http://127.0.0.1:5601/api/status"

echo "== applying the Snort3 index templates"
python3 opensearch/schema.py --os http://127.0.0.1:9200

echo "== ingesting ${minutes}m at ${BENCH_EPS} eps"
docker compose up -d generator
sleep $((minutes * 60))
docker compose stop generator >/dev/null

echo "== provisioning index pattern, dashboards, alerts and anomaly detection"
python3 opensearch/provision.py

echo "== measuring"
python3 measure.py --backend opensearch --generated results/generated.json

echo "OSD: http://127.0.0.1:5601/   OpenSearch: http://127.0.0.1:9200/"
