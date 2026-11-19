#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$repo_root"

exec scripts/run-with-ssh-agent.sh ansible-playbook playbooks/check_scrape_cadence.yml "$@"
