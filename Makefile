SHELL := /bin/bash
.DEFAULT_GOAL := help

# ==============================================================================
# docker-stack-iac convenience wrapper
# ==============================================================================

# Ansible Vault password file (outside the repo), exported under Ansible's own
# env-var name so every ansible-* invocation picks it up.
export ANSIBLE_VAULT_PASSWORD_FILE := $(HOME)/.config/projects/docker-stack-iac/ansible_vault_password
VAULT_EXAMPLE := inventory/host_vars/example/vault.yml.example

# Fixed paths (not operator knobs): the playbooks and inventory are part of the
# repo layout. Non-mainstream cases can call ansible directly.
ANS_PLAY := ansible-playbook
INV      := inventory/hosts.yml

# Unified operator hint, printed only when a vault command cannot decrypt a
# file (the vault password is missing or does not match).
VAULT_PASSWORD_HINT := ERROR: Ansible Vault cannot decrypt this file - the password in $(ANSIBLE_VAULT_PASSWORD_FILE) is missing or incorrect. Restore the original password, or re-encrypt the vault file with the current one.

# Per-host vault target. HOST=<hostname> overrides; otherwise the single managed
# host is auto-detected from the inventory (which requires the vault password,
# so it is resolved at recipe time, after vault-init has run).
HOST ?=
EFFECTIVE_HOST = $(if $(HOST),$(HOST),$(shell ansible-inventory --list 2>/dev/null | python3 -c "import sys,json; h=json.load(sys.stdin).get('_meta',{}).get('hostvars',{}); print(next(iter(h)) if len(h)==1 else '')" 2>/dev/null))
HOST_GUARD = test -n "$(EFFECTIVE_HOST)" || { echo "ERROR: could not determine HOST (no single managed host); pass HOST=<hostname>."; exit 1; }

# Management address written into the inventory entry by host-init. Empty writes
# the CHANGE_ME_HOST_IP placeholder, which the site preflight rejects until it is
# replaced with the host's real address.
HOST_IP ?=

# Operator knobs for the scaffolding target. They are command-line inputs: a
# value inherited from the environment is called out, because make lets an
# environment variable win over the file default silently.
$(foreach v,HOST HOST_IP,$(if $(filter environment,$(origin $(v))),$(warning $(v) is inherited from the environment; pass $(v)=... explicitly if unintended)))

# Vault filename for vault-view / vault-edit (empty => vault.yml)
FILE ?=

# Focused-deploy tag(s) for deploy / dry-run (comma-separated)
TAGS ?=

# Refresh SSH host keys before connecting (HOST_KEY=1). Useful after a managed
# host is rebuilt: its new host key would otherwise fail the "host key changed"
# check. hostkey-init scans every inventory host and (re)writes its key into
# the control node's known_hosts. deploy/dry-run/host-bootstrap call it when set.
HOST_KEY ?=
# known_hosts file to write (control node). Defaults to OpenSSH's user file.
KNOWN_HOSTS ?= $(HOME)/.ssh/known_hosts

# Public targets, listed by `make help`. Internal install/agent helpers
# (ensure-*, keychain-*, agent-needed, agent-fallback, agent-load, agent-check)
# are deliberately absent: they are only invoked by `install` and the agent
# fallback.
# Public targets, listed by `make help` in this exact order. Internal helpers
# (ensure-*, keychain-*, agent-*) are deliberately not listed.
HELP_TARGETS := install host-init host-bootstrap vault-init vault-edit vault-view \
                dry-run deploy list print bench restore \
                help

.PHONY: help install \
        vault-init host-init vault-edit vault-view \
        dry-run deploy host-bootstrap \
        list print bench restore

# Internal helpers (not listed in `make help`; not part of the public interface).
.PHONY: ensure-sshpass ensure-keychain keychain-fetch verify-keychain-pin \
        ensure-ansible-collections \
        agent-needed agent-fallback agent-ensure agent-load agent-check lint hostkey-init

help: ## Show this help
	@printf '\nUsage: make <target> [VAR=value ...]\n\n'
	@awk -v order="$(HELP_TARGETS)" 'BEGIN { FS=":.*?## "; n=split(order, a, " "); for (i=1;i<=n;i++) rank[a[i]]=i } \
		/^[a-zA-Z0-9_-]+:.*?## / { if ($$1 in rank) desc[$$1]=$$2 } \
		END { for (i=1;i<=n;i++) { t=a[i]; if (t in desc) printf "  \033[36m%-25s\033[0m %s\n", t, desc[t] } }' \
		$(MAKEFILE_LIST)
	@printf '\n'

# ------------------------------------------------------------------------------
# Setup
# ------------------------------------------------------------------------------

# `install` is the single entry point that ensures every control-node dependency
# is present and fails loudly otherwise. The helpers below are internal (not
# shown by `make help` and not in the public .PHONY set).
SSHPASS_BIN ?= $(HOME)/.local/bin/sshpass

# (internal) Ensure sshpass is installed: passwordless sudo => apt-get, else a
# rootless extract into SSHPASS_BIN. Aborts when neither path works.
ensure-sshpass:
	@set -e; \
	if command -v sshpass >/dev/null 2>&1 || [ -x "$(SSHPASS_BIN)" ]; then \
		echo "sshpass: present"; exit 0; \
	fi; \
	if sudo -n true >/dev/null 2>&1 && sudo -n apt-get install -y sshpass >/dev/null 2>&1; then \
		echo "sshpass: installed via apt-get"; exit 0; \
	fi; \
	echo "sshpass: installing rootless into $(dir $(SSHPASS_BIN))..."; \
	tmp=$$(mktemp -d); trap 'rm -rf "$$tmp"' EXIT; \
	if ( cd "$$tmp" && apt-get download sshpass >/dev/null 2>&1 && dpkg-deb -x sshpass_*.deb root ) \
	   && [ -x "$$tmp/root/usr/bin/sshpass" ]; then \
		mkdir -p "$(dir $(SSHPASS_BIN))"; \
		install -m 0755 "$$tmp/root/usr/bin/sshpass" "$(SSHPASS_BIN)"; \
		echo "sshpass installed: $(SSHPASS_BIN)"; exit 0; \
	fi; \
	echo "ERROR: could not install sshpass on the control node."; \
	echo "Install it manually, or use key-only bootstrap credentials (no sshpass needed)."; \
	exit 1

# Keychain 3 (single pinned zipapp) is the control node's ssh-agent fallback: it
# is only needed when a configured private key has file permissions OpenSSH
# refuses (e.g. the WSL /mnt/c mount, mode 0777). The download URL is fixed; a
# failure aborts so the operator can place the asset manually and re-run.
KEYCHAIN_PIN     := $(CURDIR)/keychain.pin
KEYCHAIN_VERSION := $(shell awk '!/^#/ && NF {print $$1; exit}' $(KEYCHAIN_PIN))
KEYCHAIN_SHA256  := $(shell awk '!/^#/ && NF {print $$2; exit}' $(KEYCHAIN_PIN) | sed 's/^sha256://')
KEYCHAIN_URL     ?= https://github.com/danielrobbins/keychain/releases/download/$(KEYCHAIN_VERSION)/keychain-$(KEYCHAIN_VERSION).pyz
KEYCHAIN_BIN     ?= $(HOME)/.local/bin/keychain
KEYCHAIN_CACHE   ?= $(HOME)/.cache/docker-stack-iac
KEYCHAIN_ASSET   := $(KEYCHAIN_CACHE)/keychain-$(KEYCHAIN_VERSION).pyz
# Start (or reuse) the Keychain agent in the CURRENT shell; --eval prints the
# SSH_AUTH_SOCK / SSH_AGENT_PID exports on stdout (banner goes to stderr).
KEYCHAIN_AGENT   := eval "$$($(KEYCHAIN_BIN) agent start --eval --quiet 2>/dev/null)"

# ------------------------------------------------ shared ssh-agent runner ----
# Identical across the 5 IaC projects: the generic scripts/run-with-ssh-agent.sh
# is driven by the SSH_AGENT_* environment variables, so only the per-project
# values below differ (the private-key hostvar names, and the inventory/playbook
# paths already defined above). The agent is prepared proactively only when a
# configured key has permissions OpenSSH would refuse (e.g. WSL /mnt/c), and the
# runner retries once on a refused-key failure as a safety net.
SSH_AGENT_ENV   ?= $(HOME)/.cache/iac/ssh-agent.env
SSH_AGENT_RUN   ?= $(CURDIR)/scripts/run-with-ssh-agent.sh
# Per-project fork: hostvars holding the control-node private-key paths.
SSH_AGENT_KEY_VARS ?= vault_host_ansible_ssh_privkey_file vault_host_admin_ssh_privkey_file vault_host_root_ssh_privkey_file
export SSH_AGENT_ENV
export SSH_AGENT_KEYCHAIN_BIN  := $(KEYCHAIN_BIN)
export SSH_AGENT_ANS_PLAY      := $(ANS_PLAY)
export SSH_AGENT_INVENTORY     := $(INV)
export SSH_AGENT_LOAD_PLAYBOOK := playbooks/ssh_agent_load.yml

# (shared) Probe: exit 0 when a configured private key has unsafe permissions
# (group/other bits set, e.g. 0777), i.e. OpenSSH would refuse it.
SSH_AGENT_PROBE := ansible-inventory -i $(INV) --list 2>/dev/null | SSH_AGENT_KEY_VARS="$(SSH_AGENT_KEY_VARS)" python3 -c "import json,os,sys; names=os.environ['SSH_AGENT_KEY_VARS'].split(); vs=json.load(sys.stdin).get('_meta',{}).get('hostvars',{}); ks={os.path.expanduser(h.get(v)) for h in vs.values() for v in names if h.get(v)}; sys.exit(0 if any(os.path.isfile(k) and (os.stat(k).st_mode & 0o077) for k in ks) else 1)"

# (shared) Canned recipe: prepare the Keychain ssh-agent. Reuse a loaded agent;
# otherwise start Keychain and load the configured keys. SSH_AGENT_FORCE=1 skips
# the permission probe. Writes SSH_AGENT_ENV for the runner to source.
define SSH_AGENT_PREPARE
	@set -e; \
	mkdir -p "$$(dirname "$(SSH_AGENT_ENV)")"; \
	rm -f "$(SSH_AGENT_ENV)"; \
	if [ -n "$${SSH_AUTH_SOCK:-}" ] && ssh-add -l >/dev/null 2>&1; then \
		echo "ssh-agent: reusing loaded agent"; \
		echo "export SSH_AUTH_SOCK='$$SSH_AUTH_SOCK'" > "$(SSH_AGENT_ENV)"; exit 0; \
	fi; \
	if [ "$(SSH_AGENT_FORCE)" != "1" ] && ! $(SSH_AGENT_PROBE); then \
		echo "ssh-agent: not needed (keys usable or password auth)"; exit 0; \
	fi; \
	echo "ssh-agent: starting Keychain and loading keys"; \
	eval "$$($(KEYCHAIN_BIN) agent start --eval --quiet 2>/dev/null)"; \
	echo "export SSH_AUTH_SOCK='$$SSH_AUTH_SOCK'" > "$(SSH_AGENT_ENV)"; \
	$(ANS_PLAY) -i $(INV) $(SSH_AGENT_LOAD_PLAYBOOK)
endef

# (internal) download the pinned Keychain asset into the fixed cache path
keychain-fetch:
	@set -e; \
	if [ -f "$(KEYCHAIN_ASSET)" ] \
	   && printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_ASSET)" | sha256sum -c - >/dev/null 2>&1; then \
		exit 0; \
	fi; \
	mkdir -p "$(KEYCHAIN_CACHE)"; \
	echo "downloading keychain $(KEYCHAIN_VERSION)..."; \
	if ! curl -fsSL -o "$(KEYCHAIN_ASSET).tmp" "$(KEYCHAIN_URL)"; then \
		rm -f "$(KEYCHAIN_ASSET).tmp"; \
		echo "ERROR: failed to download Keychain v$(KEYCHAIN_VERSION)."; \
		echo "Download it manually to $(KEYCHAIN_ASSET) and re-run."; \
		exit 1; \
	fi; \
	mv "$(KEYCHAIN_ASSET).tmp" "$(KEYCHAIN_ASSET)"

# (internal) verify the pinned Keychain asset SHA256 (no install)
verify-keychain-pin: keychain-fetch
	@printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_ASSET)" | sha256sum -c -
	@echo "keychain pin OK: v$(KEYCHAIN_VERSION)"

# (internal) ensure Keychain 3 is installed at the pinned version
ensure-keychain: verify-keychain-pin
	@set -e; \
	if [ -f "$(KEYCHAIN_BIN)" ] \
	   && printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_BIN)" | sha256sum -c - >/dev/null 2>&1; then \
		echo "keychain: v$(KEYCHAIN_VERSION) ($(KEYCHAIN_BIN))"; exit 0; \
	fi; \
	printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_ASSET)" | sha256sum -c -; \
	mkdir -p "$(dir $(KEYCHAIN_BIN))"; \
	install -m 0755 "$(KEYCHAIN_ASSET)" "$(KEYCHAIN_BIN)"; \
	echo "keychain installed: $(KEYCHAIN_BIN) (v$(KEYCHAIN_VERSION))"

# Install the pinned control-node toolchain (mise/asdf), the Ansible collections
# declared in requirements.yml, and the control-node CLI dependencies.
install: ensure-sshpass ensure-keychain ## Install the pinned toolchain, collections, and control-node dependencies
	@if command -v mise >/dev/null 2>&1; then \
		echo "installing pinned toolchain with mise..."; \
		mise install; \
	elif command -v asdf >/dev/null 2>&1; then \
		echo "installing pinned toolchain with asdf..."; \
		asdf install; \
	else \
		echo "ERROR: neither mise nor asdf found on the control node."; \
		echo "Install mise (https://mise.jdx.dev) or asdf (https://asdf-vm.com),"; \
		echo "then re-run 'make install'."; \
		exit 1; \
	fi
	@$(MAKE) --no-print-directory ensure-ansible-collections

# Internal. Install/refresh the pinned Ansible collections into the
# project-local `collections/` dir (selected by ansible.cfg's `collections_path`,
# which REPLACES the global ~/.ansible/collections). ansible-galaxy is
# idempotent and version-aware: it no-ops when the pinned versions are present,
# and installs/upgrades to the exact requirements.yml pins otherwise.
ensure-ansible-collections:
	@ansible-galaxy collection install -r requirements.yml

# (internal) Diagnostic probe: exit 0 when a configured private key would be
# refused by OpenSSH. Shared across the 5 projects.
agent-needed: vault-init
	@$(SSH_AGENT_PROBE)

# (internal) Prepare the Keychain ssh-agent, probe-gated (Ansible targets).
agent-fallback: ensure-keychain
	$(SSH_AGENT_PREPARE)

# (internal) Prepare the Keychain ssh-agent unconditionally. Unused by this
# Ansible-only project, kept so the block is identical across the 5 projects.
agent-ensure: ensure-keychain
	$(SSH_AGENT_PREPARE)
agent-ensure: SSH_AGENT_FORCE := 1

# (internal) Load the connection keys into the Keychain ssh-agent
agent-load: vault-init ensure-keychain
	@$(KEYCHAIN_AGENT); \
	$(ANS_PLAY) playbooks/ssh_agent_load.yml

# (internal) Ensure the Keychain agent has identities loaded
agent-check: ensure-keychain
	@$(KEYCHAIN_AGENT); \
	if ssh-add -l >/dev/null 2>&1; then \
		echo "ssh-agent: identities loaded"; \
	else \
		echo "ERROR: the Keychain ssh-agent has no identities loaded."; \
		echo "Load the connection keys with: make agent-load"; \
		exit 1; \
	fi

# ------------------------------------------------------------------------------
# Vault
# ------------------------------------------------------------------------------

vault-init: ## One-time: generate the vault password (idempotent)
	@mkdir -p $(dir $(ANSIBLE_VAULT_PASSWORD_FILE))
	@if [ ! -s $(ANSIBLE_VAULT_PASSWORD_FILE) ]; then \
		openssl rand -base64 32 > $(ANSIBLE_VAULT_PASSWORD_FILE); \
		chmod 600 $(ANSIBLE_VAULT_PASSWORD_FILE); \
		echo "vault password generated: $(ANSIBLE_VAULT_PASSWORD_FILE) (BACK IT UP in a password manager)"; \
	fi
	@test "$$(wc -c < $(ANSIBLE_VAULT_PASSWORD_FILE))" -ge 44 || { echo "ERROR: vault password too weak"; exit 1; }
	@f=""; \
	for c in $$(find inventory -type f -name 'vault*.yml' 2>/dev/null); do \
		if head -c 16 "$$c" | grep -q 'ANSIBLE_VAULT'; then f="$$c"; break; fi; \
	done; \
	if [ -n "$$f" ] && command -v ansible-vault >/dev/null 2>&1; then \
		ansible-vault view "$$f" >/dev/null 2>&1 \
			|| { printf '%s\n' "$(VAULT_PASSWORD_HINT)" >&2; exit 1; }; \
	fi

host-init: vault-init ## Scaffold host_vars/<HOST> + the inventory entry from the example (comment-free); HOST= (auto-detected, else docker-1), IP= (omitted => CHANGE_ME_HOST_IP)
	@[ -e $(INV) ] || { python3 $(CURDIR)/scripts/render_clean_template.py inventory/hosts.yml.example $(INV); echo "created $(INV) from example (comments stripped)"; }; \
	host="$(HOST)"; [ -n "$$host" ] || host="$(EFFECTIVE_HOST)"; [ -n "$$host" ] || host="docker-1"; \
	ip="$(HOST_IP)"; [ -n "$$ip" ] || ip="CHANGE_ME_HOST_IP"; \
	d="inventory/host_vars/$$host"; mkdir -p "$$d"; \
	if [ ! -s "$$d/main.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py inventory/host_vars/example/main.yml "$$d/main.yml"; \
		echo "host config created: $$d/main.yml"; \
	else \
		echo "host config exists: $$d/main.yml"; \
	fi; \
	if [ ! -s "$$d/vault.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py $(VAULT_EXAMPLE) "$$d/vault.yml"; \
		ansible-vault encrypt "$$d/vault.yml"; \
		echo "encrypted vault created: $$d/vault.yml"; \
	else \
		echo "vault file exists: $$d/vault.yml"; \
	fi; \
	entry=$$(python3 $(CURDIR)/scripts/ensure_inventory_host.py $(INV) "$$host" --group docker_hosts --ansible-host "$$ip" $(if $(FORCE_IP),--force)); \
	printf '%s\n' "$$entry"; \
	effective_host=$$(printf '%s\n' "$$entry" | sed -n 's/^effective ansible_host=//p'); \
	placeholders=$$( { ansible-vault view "$$d/vault.yml" 2>/dev/null || cat "$$d/vault.yml"; } | grep -c 'CHANGE_ME' || true); \
	printf '%s\n' \
		"" \
		"Scaffold ready: $(INV) (host $$host, ansible_host: $${effective_host:-unset}) + $$d/main.yml + $$d/vault.yml (encrypted)." \
		"Vault placeholders remaining: $$placeholders (every CHANGE_ME_* value is operator input that must be filled in;" \
		"generated values — keys, passwords, tokens — fill themselves on the first deploy)." \
		"  edit the vault: make vault-edit HOST=$$host    verify: make print HOST=$$host"

vault-edit: vault-init ## Edit a per-host vault (plaintext auto-encrypted first; HOST=, FILE=)
	@$(HOST_GUARD); \
	f="inventory/host_vars/$(EFFECTIVE_HOST)/$(if $(FILE),$(FILE),vault.yml)"; \
	if [ ! -f "$$f" ]; then echo "No such vault file: $$f" >&2; exit 1; fi; \
	if grep -q 'ANSIBLE_VAULT' "$$f"; then :; else \
		echo "Encrypting plaintext $$f before editing..."; \
		ansible-vault encrypt "$$f"; \
	fi; \
	ansible-vault edit "$$f"

vault-view: vault-init ## View a per-host vault (read-only; HOST=, FILE=; default vault.yml)
	@$(HOST_GUARD); \
	for f in $(if $(FILE),$(FILE),vault.yml); do \
		p="inventory/host_vars/$(EFFECTIVE_HOST)/$$f"; \
		printf '\n\033[1m== %s ==\033[0m\n' "$$p"; \
		if [ ! -f "$$p" ]; then echo "(missing)"; continue; fi; \
		if grep -q 'ANSIBLE_VAULT' "$$p"; then \
			ansible-vault view "$$p" 2>/dev/null \
				|| { printf '%s\n' "$(VAULT_PASSWORD_HINT)" >&2; exit 1; }; \
		else cat "$$p"; fi; \
	done

# ------------------------------------------------------------------------------
# Server
# ------------------------------------------------------------------------------

# (internal) Syntax check + ansible-lint (invoked by CI).
lint: vault-init
	$(ANS_PLAY) --syntax-check playbooks/site.yml
	$(ANS_PLAY) --syntax-check playbooks/bootstrap.yml
	$(ANS_PLAY) --syntax-check playbooks/ssh_agent_load.yml
	$(ANS_PLAY) --syntax-check playbooks/gpu_bench.yml
	$(ANS_PLAY) --syntax-check playbooks/list.yml
	$(ANS_PLAY) --syntax-check playbooks/restore.yml
	$(ANS_PLAY) --syntax-check playbooks/prune_series.yml
	$(ANS_PLAY) --syntax-check playbooks/grafana.yml
	$(ANS_PLAY) --syntax-check playbooks/host_keys.yml
	ansible-lint playbooks/site.yml playbooks/bootstrap.yml playbooks/ssh_agent_load.yml playbooks/gpu_bench.yml playbooks/list.yml playbooks/restore.yml playbooks/host_keys.yml

# (internal) Scan every inventory host and (re)write its SSH host key into the
# control node's known_hosts (removing any stale entry first). Invoked by
# deploy/dry-run/host-bootstrap when HOST_KEY=1, and usable standalone.
hostkey-init: vault-init
	@set -e; \
	nh="$(KNOWN_HOSTS)"; mkdir -p "$$(dirname "$$nh")"; tmp=$$(mktemp); \
	$(ANS_PLAY) playbooks/host_keys.yml -e host_keys_out="$$tmp" >/dev/null; \
	mapfile -t lines < <(python3 -c "import json; [print(f\"{t['name']}\t{t['host']}\t{t['port']}\") for t in json.load(open('$$tmp'))]"); \
	rm -f "$$tmp"; \
	if [ "$${#lines[@]}" -eq 0 ]; then echo "ERROR: no hosts resolved from the inventory."; exit 1; fi; \
	for line in "$${lines[@]}"; do \
		name=$$(printf '%s' "$$line" | cut -f1); host=$$(printf '%s' "$$line" | cut -f2); port=$$(printf '%s' "$$line" | cut -f3); \
		echo "host key: $$name ($$host:$$port)"; \
		ssh-keygen -R "$$host" -f "$$nh" >/dev/null 2>&1 || true; \
		if [ "$$port" != "22" ]; then ssh-keygen -R "[$$host]:$$port" -f "$$nh" >/dev/null 2>&1 || true; fi; \
		ssh-keyscan -T 5 -p "$$port" -t rsa,ecdsa,ed25519 "$$host" >> "$$nh" 2>/dev/null || { echo "ERROR: ssh-keyscan failed for $$host:$$port"; exit 1; }; \
	done; \
	echo "host keys refreshed in $$nh"

dry-run: vault-init agent-fallback ## Dry-run (--check --diff; TAGS=... focuses)
	@set -e; \
	if [ -n "$(HOST_KEY)" ]; then $(MAKE) --no-print-directory hostkey-init; fi; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/site.yml --check --diff $(if $(TAGS),--tags $(TAGS))

deploy: vault-init agent-fallback ## Bootstrap the accounts, then full baseline deploy; TAGS=... focuses; FLUSH=1 bypasses the fact cache; HOST_KEY=1 refreshes host keys first
	@set -e; \
	if [ -n "$(HOST_KEY)" ]; then $(MAKE) --no-print-directory hostkey-init; fi; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/bootstrap.yml; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/site.yml $(if $(FLUSH),--flush-cache) $(if $(TAGS),--tags $(TAGS))

# Bootstrap only (idempotent): create the ansible service account and any
# configured admin account, without running the site deploy.
host-bootstrap: vault-init agent-fallback ## Create the ansible service account (bootstrap.yml); HOST_KEY=1 refreshes host keys first
	@set -e; \
	if [ -n "$(HOST_KEY)" ]; then $(MAKE) --no-print-directory hostkey-init; fi; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/bootstrap.yml

# ------------------------------------------------------------------------------
# Operations
# ------------------------------------------------------------------------------

list: vault-init ## List deployed web UI URLs and login usernames
	@log=$$(mktemp); \
	if $(ANS_PLAY) playbooks/list.yml >"$$log" 2>&1; then \
		cat .cache/endpoints.txt; \
	else \
		cat "$$log"; rm -f "$$log"; exit 1; \
	fi; \
	rm -f "$$log"

print: vault-init ## Print resolved host vars (incl. decrypted vault)
	@$(HOST_GUARD); \
	ansible-inventory --host $(EFFECTIVE_HOST) --yaml

bench: vault-init agent-fallback ## Benchmark GPU paths of the hwaccel containers, failing on a broken GPU (opt-in, serial); ALLOW_FAILURES=1 to only report
	@$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/gpu_bench.yml $(if $(ALLOW_FAILURES),-e gpu_bench_allow_failures=true)

restore: vault-init agent-fallback ## Restore from a backup archive (BACKUP_BACKEND=borgmatic|borgui ARCHIVE=latest ONLY=comp1,comp2 PASSPHRASE=...)
	@BACKUP_BACKEND="$(BACKUP_BACKEND)" ARCHIVE="$(ARCHIVE)" ONLY="$(ONLY)" RESTORE_PASSPHRASE="$(PASSPHRASE)" \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/restore.yml

.PHONY: prune-series
prune-series: vault-init agent-fallback ## Drop every Prometheus series of INSTANCE=<name> (needs prometheus_admin_api_enabled)
	@if [ -z "$(INSTANCE)" ]; then echo "Usage: make prune-series INSTANCE=<instance>" >&2; exit 1; fi
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/prune_series.yml -e prune_instance=$(INSTANCE)

.PHONY: grafana
grafana: vault-init agent-fallback ## Ensure the Grafana automation SA+token, kiosk playlist, and correlations (API-driven)
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/grafana.yml
