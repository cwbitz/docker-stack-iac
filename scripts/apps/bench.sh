#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

extra=()
if [ -n "${ALLOW_FAILURES:-}" ]; then
  extra=(-e gpu_bench_allow_failures=true)
fi

exec scripts/run-with-ssh-agent.sh ansible-playbook playbooks/gpu_bench.yml "${extra[@]}" "$@"
