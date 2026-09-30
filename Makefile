SHELL := /bin/bash
.DEFAULT_GOAL := help

# ==============================================================================
# docker-stack-iac convenience wrapper
# ==============================================================================

# Ansible vault password file lives OUTSIDE the repo (never committed).
# Generated idempotently by 'ans-vault-init'. Legacy locations are migrated on
# first run so existing encrypted vaults keep working.
ANSIBLE_VAULT_PASSWORD := $(HOME)/.config/projects/docker-stack-iac/ansible_vault_password
LEGACY_ANSIBLE_VAULT_PASSWORDS := \
	$(HOME)/.config/projects/docker-stack-iac/vault_password \
	$(HOME)/.config/projects/ansible-docker-stack-deployer/vault_pass \
	$(HOME)/.ansible/vault_pass
VAULT_EXAMPLE := inventory/host_vars/example/vault.yml.example

# Per-host vault target (HOST=<hostname>, e.g. HOST=docker-1)
HOST ?= docker-1

# Focused-deploy tag(s) for ans-tags / ans-check / ans-flush (comma-separated)
TAGS ?=

export ANSIBLE_VAULT_PASSWORD_FILE := $(ANSIBLE_VAULT_PASSWORD)

.PHONY: help \
        ans-vault-init ans-vault-new ans-vault-edit ans-vault-view ans-vault-rekey \
        check-deps install-sshpass-local keychain-fetch verify-keychain-pin check-keychain \
        agent-setup ssh-agent-load check-ssh-agent \
        ans-deps ans-deps-tools ans-lint ans-check \
        ans-site host-bootstrap ans-bootstrap ans-tags ans-docker ans-db ans-infra \
        ans-observability ans-productivity ans-dev ans-hms ans-backup \
        ans-creds ans-flush ans-vars ans-tags-list ans-ping gpu-bench \
        clean

##@ General

help: ## Show grouped targets and overridable variables
	@printf '\nUsage: make <target> [VAR=value ...]\n'
	@awk 'BEGIN {FS = ":.*?## "} \
		/^##@/ { printf "\n\033[1m%s\033[0m\n", substr($$0, 5); next } \
		/^[a-zA-Z0-9_-]+:.*?## / { printf "  \033[36m%-23s\033[0m %s\n", $$1, $$2 }' \
		$(MAKEFILE_LIST)
	@printf '\n\033[1mVariables (override on the command line)\033[0m\n'
	@printf '  \033[36m%-23s\033[0m %s\n' \
		'HOST'          'per-host target for ans-vars/ans-vault-edit/view (default: docker-1)' \
		'TAGS'          'focused tags for ans-tags/ans-check/ans-flush, e.g. TAGS=traefik,postgres' \
		'KEYCHAIN_PYZ'  'path to a local Keychain asset (offline install)' \
		'KEYCHAIN_BIN'  'Keychain install path (default: ~/.local/bin/keychain)' \
		'KEYCHAIN_CACHE' 'Keychain download cache (default: ~/.cache/docker-stack-iac)' \
		'KEYCHAIN_URL'  'Keychain download URL override' \
		'SSHPASS_BIN'   'rootless sshpass install path (default: ~/.local/bin/sshpass)'
	@printf '\n'

##@ Vault

ans-vault-init: ## One-time: generate vault password (idempotent, auto-generates if missing)
	@mkdir -p $(dir $(ANSIBLE_VAULT_PASSWORD))
	@if [ ! -s $(ANSIBLE_VAULT_PASSWORD) ]; then \
		migrated=""; \
		for legacy in $(LEGACY_ANSIBLE_VAULT_PASSWORDS); do \
			if [ -s "$$legacy" ]; then \
				cp "$$legacy" $(ANSIBLE_VAULT_PASSWORD); \
				chmod 600 $(ANSIBLE_VAULT_PASSWORD); \
				migrated="$$legacy"; \
				break; \
			fi; \
		done; \
		if [ -n "$$migrated" ]; then \
			echo "vault password migrated: $$migrated -> $(ANSIBLE_VAULT_PASSWORD)"; \
			if [ "$$(wc -c < $(ANSIBLE_VAULT_PASSWORD))" -lt 44 ]; then \
				echo "WARN: migrated password is weak (< 44 bytes); rotate it via 'make ans-vault-rekey'"; \
			fi; \
		else \
			openssl rand -base64 32 > $(ANSIBLE_VAULT_PASSWORD); \
			chmod 600 $(ANSIBLE_VAULT_PASSWORD); \
			echo "vault password generated: $(ANSIBLE_VAULT_PASSWORD) (BACK IT UP in a password manager)"; \
			test "$$(wc -c < $(ANSIBLE_VAULT_PASSWORD))" -ge 44 || { echo "ERROR: vault password too weak"; exit 1; }; \
		fi; \
	else \
		echo "vault password exists: $(ANSIBLE_VAULT_PASSWORD)"; \
	fi

ans-vault-rekey: ans-vault-init ## Re-encrypt all per-host vaults with a fresh strong password
	@openssl rand -base64 32 > $(ANSIBLE_VAULT_PASSWORD).new
	@chmod 600 $(ANSIBLE_VAULT_PASSWORD).new
	@for f in $$(find inventory/host_vars -type f -name 'vault*.yml'); do \
		ansible-vault rekey --new-vault-password-file $(ANSIBLE_VAULT_PASSWORD).new "$$f" || exit 1; \
	done
	@mv $(ANSIBLE_VAULT_PASSWORD).new $(ANSIBLE_VAULT_PASSWORD)
	@echo "vault password rotated: $(ANSIBLE_VAULT_PASSWORD) (BACK IT UP in a password manager)"

ans-vault-new: ans-vault-init ## Create an encrypted per-host vault from the example (HOST=<hostname>)
	@mkdir -p inventory/host_vars/$(HOST)
	@if [ ! -s inventory/host_vars/$(HOST)/vault.yml ]; then \
		ansible-vault encrypt --output=inventory/host_vars/$(HOST)/vault.yml $(VAULT_EXAMPLE); \
		echo "encrypted vault created: inventory/host_vars/$(HOST)/vault.yml (fill via 'make ans-vault-edit HOST=$(HOST)')"; \
	else \
		echo "vault file exists: inventory/host_vars/$(HOST)/vault.yml"; \
	fi

ans-vault-edit: ans-vault-init ## Edit encrypted per-host vault (HOST=<hostname>, default docker-1)
	ansible-vault edit inventory/host_vars/$(HOST)/vault.yml

ans-vault-view: ans-vault-init ## View decrypted per-host vault (read-only) (HOST=<hostname>, default docker-1)
	ansible-vault view inventory/host_vars/$(HOST)/vault.yml

##@ Dependencies

# Control-node CLI tooling. sshpass is needed ONLY for password bootstrap and is
# installed automatically (passwordless sudo when available, otherwise rootless
# into ~/.local/bin). Keychain 3 (pinned, single zipapp) provides the
# long-running ssh-agent so private keys whose permissions cannot be fixed (e.g.
# on the WSL /mnt/c mount) can still be loaded via stdin (`ssh-add - < key`).
KEYCHAIN_PIN     := $(CURDIR)/keychain.pin
KEYCHAIN_VERSION := $(shell awk '!/^#/ && NF {print $$1; exit}' $(KEYCHAIN_PIN))
KEYCHAIN_SHA256  := $(shell awk '!/^#/ && NF {print $$2; exit}' $(KEYCHAIN_PIN) | sed 's/^sha256://')
KEYCHAIN_URL     ?= https://github.com/danielrobbins/keychain/releases/download/$(KEYCHAIN_VERSION)/keychain-$(KEYCHAIN_VERSION).pyz
KEYCHAIN_BIN     ?= $(HOME)/.local/bin/keychain
KEYCHAIN_CACHE   ?= $(HOME)/.cache/docker-stack-iac
KEYCHAIN_ASSET   := $(KEYCHAIN_CACHE)/keychain-$(KEYCHAIN_VERSION).pyz
KEYCHAIN_PYZ     ?=
# Start (or reuse) the Keychain agent in the CURRENT shell; --eval prints the
# SSH_AUTH_SOCK / SSH_AGENT_PID exports on stdout (banner goes to stderr).
KEYCHAIN_AGENT   := eval "$$($(KEYCHAIN_BIN) agent start --eval --quiet 2>/dev/null)"
SSHPASS_BIN      ?= $(HOME)/.local/bin/sshpass

check-deps: ## Ensure control-node CLI prerequisites (sshpass; auto-installs)
	@set -e; \
	if command -v sshpass >/dev/null 2>&1 || [ -x "$(SSHPASS_BIN)" ]; then \
		echo "sshpass: present"; \
	elif sudo -n true >/dev/null 2>&1; then \
		echo "sshpass: installing via sudo apt-get..."; \
		sudo -n apt-get install -y sshpass; \
	else \
		echo "sshpass: installing rootless into $(dir $(SSHPASS_BIN))..."; \
		$(MAKE) --no-print-directory install-sshpass-local; \
	fi

install-sshpass-local: ## (internal) install sshpass into ~/.local without root
	@set -e; \
	tmp=$$(mktemp -d); \
	trap 'rm -rf "$$tmp"' EXIT; \
	cd "$$tmp"; \
	apt-get download sshpass >/dev/null 2>&1; \
	dpkg-deb -x sshpass_*.deb root; \
	mkdir -p "$(dir $(SSHPASS_BIN))"; \
	install -m 0755 root/usr/bin/sshpass "$(SSHPASS_BIN)"; \
	echo "sshpass installed: $(SSHPASS_BIN)"

##@ Keychain (SSH agent)

keychain-fetch: ## (internal) download the pinned Keychain asset into the cache
	@set -e; \
	mkdir -p "$(KEYCHAIN_CACHE)"; \
	if [ -n "$(KEYCHAIN_PYZ)" ] || [ -f "$(KEYCHAIN_ASSET)" ]; then exit 0; fi; \
	echo "downloading keychain $(KEYCHAIN_VERSION)..."; \
	curl -fsSL -o "$(KEYCHAIN_ASSET).tmp" "$(KEYCHAIN_URL)"; \
	mv "$(KEYCHAIN_ASSET).tmp" "$(KEYCHAIN_ASSET)"

verify-keychain-pin: keychain-fetch ## Verify the pinned Keychain asset SHA256 (no install)
	@set -e; \
	src="$(if $(KEYCHAIN_PYZ),$(KEYCHAIN_PYZ),$(KEYCHAIN_ASSET))"; \
	printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$$src" | sha256sum -c -; \
	echo "keychain pin OK: v$(KEYCHAIN_VERSION)"

check-keychain: keychain-fetch ## Ensure Keychain 3 (pinned) is installed (auto-download + SHA256)
	@set -e; \
	if [ -f "$(KEYCHAIN_BIN)" ] \
	   && printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_BIN)" | sha256sum -c - >/dev/null 2>&1; then \
		echo "keychain: v$(KEYCHAIN_VERSION) ($(KEYCHAIN_BIN))"; exit 0; \
	fi; \
	src="$(if $(KEYCHAIN_PYZ),$(KEYCHAIN_PYZ),$(KEYCHAIN_ASSET))"; \
	printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$$src" | sha256sum -c -; \
	mkdir -p "$$(dirname "$(KEYCHAIN_BIN)")"; \
	install -m 0755 "$$src" "$(KEYCHAIN_BIN)"; \
	echo "keychain installed: $(KEYCHAIN_BIN) (v$(KEYCHAIN_VERSION))"

agent-setup: check-keychain ## Append Keychain agent startup to ~/.bashrc (idempotent)
	@set -e; \
	rc="$$HOME/.bashrc"; \
	begin="# >>> docker-stack-iac keychain >>>"; \
	end="# <<< docker-stack-iac keychain <<<"; \
	touch "$$rc"; \
	if grep -qF "$$begin" "$$rc"; then \
		echo "agent-setup: block already present in $$rc"; exit 0; \
	fi; \
	{ \
		echo ""; \
		echo "$$begin"; \
		echo 'if command -v keychain >/dev/null 2>&1; then'; \
		echo '  eval "$$(keychain agent start --eval --quiet 2>/dev/null)"'; \
		echo 'fi'; \
		echo "$$end"; \
	} >> "$$rc"; \
	echo "agent-setup: appended Keychain block to $$rc (run: source $$rc)"

ssh-agent-load: ans-vault-init check-keychain ## Load the connection keys into the Keychain ssh-agent
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/ssh_agent_load.yml

check-ssh-agent: check-keychain ## Ensure the Keychain agent has identities loaded
	@$(KEYCHAIN_AGENT); \
	if ssh-add -l >/dev/null 2>&1; then \
		echo "ssh-agent: identities loaded"; \
	else \
		echo "ERROR: the Keychain ssh-agent has no identities loaded."; \
		echo "Load the connection keys with: make ssh-agent-load"; \
		exit 1; \
	fi

##@ Ansible

ans-deps: check-deps ## Install control-node prerequisites + collections from requirements.yml
	ansible-galaxy install -r requirements.yml

# The pinned control-node toolchain lives in .tool-versions (asdf format, read
# by mise, asdf and other managers). This target is manager-agnostic.
ans-deps-tools: ## Install the pinned toolchain via the detected version manager (mise/asdf)
	@if command -v mise >/dev/null 2>&1; then \
		echo "installing pinned toolchain with mise..."; \
		mise install; \
	elif command -v asdf >/dev/null 2>&1; then \
		echo "installing pinned toolchain with asdf..."; \
		asdf install; \
	else \
		echo "ERROR: neither mise nor asdf found on the control node."; \
		echo "Install mise (https://mise.jdx.dev) or asdf (https://asdf-vm.com),"; \
		echo "then re-run 'make ans-deps-tools'."; \
		exit 1; \
	fi

ans-lint: ans-vault-init ## Syntax-check + ansible-lint all playbooks
	ansible-playbook --syntax-check playbooks/site.yml
	ansible-playbook --syntax-check playbooks/bootstrap.yml
	ansible-playbook --syntax-check playbooks/ssh_agent_load.yml
	ansible-playbook --syntax-check playbooks/gpu_bench.yml
	ansible-lint playbooks/site.yml playbooks/bootstrap.yml playbooks/ssh_agent_load.yml playbooks/gpu_bench.yml

ans-check: ans-vault-init check-deps ssh-agent-load ## Dry-run (--check --diff), optional TAGS=... (e.g. TAGS=docker)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --check --diff $(if $(TAGS),--tags $(TAGS))

##@ Deploy

ans-site: ans-vault-init check-deps ssh-agent-load ## Full baseline deploy (playbooks/site.yml, phases 2-9)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml

ans-tags: ans-vault-init check-deps ssh-agent-load ## Focused deploy by tag(s): make ans-tags TAGS=traefik,postgres
	@test -n "$(TAGS)" || { echo "ERROR: specify TAGS=<tags> (see 'make ans-tags-list')"; exit 1; }
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags $(TAGS)

# Bootstrap the ansible service account (run once per host before site.yml).
host-bootstrap: ans-vault-init check-deps ssh-agent-load ## Create the ansible service account on each host (bootstrap.yml)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/bootstrap.yml

ans-bootstrap: host-bootstrap ## Alias of host-bootstrap

# Per-phase presets (equivalent to 'make ans-tags TAGS=<phase>')
ans-docker: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 2 (Docker Engine + networks)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags docker
ans-db: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 3 (shared Postgres + Valkey)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags db
ans-infra: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 4 (infra stacks)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags infra
ans-observability: ans-vault-init check-deps ssh-agent-load ## Deploy the observability stack
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags observability
ans-productivity: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 5 (productivity stacks)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags productivity
ans-dev: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 6 (dev tooling stacks)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags dev
ans-hms: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 7 (HMS media stacks)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags hms
ans-backup: ans-vault-init check-deps ssh-agent-load ## Deploy Phase 8 (host-level backups)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/site.yml --tags backup

##@ Operations

ans-creds: ans-vault-init ## Re-print Phase 9 auto-generated bootstrap credentials
	ansible-playbook playbooks/site.yml --tags creds

gpu-bench: ans-vault-init check-deps ssh-agent-load ## Benchmark GPU paths of the hwaccel containers (opt-in, serial)
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/gpu_bench.yml

ans-flush: ans-vault-init ## Bypass the 24h fact cache, optional TAGS=... (use after topology changes)
	ansible-playbook playbooks/site.yml --flush-cache $(if $(TAGS),--tags $(TAGS))

ans-vars: ans-vault-init ## Print resolved per-host vars (HOST=<hostname>, default docker-1)
	ansible-inventory --host $(HOST) --yaml

ans-tags-list: ## List all component tags from roles and playbooks/site.yml
	@grep -rhoE 'tags:[[:space:]]*\[[^]]*\]' roles playbooks/site.yml 2>/dev/null \
		| grep -oE '[a-z][a-z0-9_]*' \
		| grep -v '^tags$$' \
		| sort -u

ans-ping: ans-vault-init ## Connectivity check of docker_hosts (over SSH)
	ansible docker_hosts -m ping

##@ Housekeeping

clean: ## Remove local fact cache and retry files
	rm -rf .ansible_cache
	rm -f *.retry
