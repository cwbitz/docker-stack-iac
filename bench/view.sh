#!/usr/bin/env bash
# Start the IDS stack without the generator (dataset frozen for inspection).
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")"
env_file=".cache/bench.env"
if [ ! -f "$env_file" ]; then
  echo "$env_file is missing; run ./run.sh once first" >&2
  exit 1
fi
# shellcheck disable=SC1090
set -a; . "$env_file"; set +a

docker compose up -d
echo "OpenSearch:          http://127.0.0.1:9200/"
echo "OpenSearch Dashboards: http://127.0.0.1:5601/"
