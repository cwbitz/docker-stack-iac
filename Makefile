SHELL := /bin/bash
.DEFAULT_GOAL := help

# ==============================================================================
# docker-stack-iac convenience wrapper
# ==============================================================================

# Ansible Vault password file (outside the repo), exported under Ansible's own
# env-var name so every ansible-* invocation picks it up.
export ANSIBLE_VAULT_PASSWORD_FILE := $(HOME)/.config/projects/docker-stack-iac/ansible_vault_password
VAULT_EXAMPLE := inventory/host_vars/example/vault.yml.example

# Unified operator hint, printed only when a vault command cannot decrypt a
# file (the vault password is missing or does not match).
VAULT_PASSWORD_HINT := ERROR: Ansible Vault cannot decrypt this file - the password in $(ANSIBLE_VAULT_PASSWORD_FILE) is missing or incorrect. Restore the original password, or re-encrypt the vault file with the current one.

# Per-host vault target. HOST=<hostname> overrides; otherwise the single managed
# host is auto-detected from the inventory (which requires the vault password,
# so it is resolved at recipe time, after vault-init has run).
HOST ?=
EFFECTIVE_HOST = $(if $(HOST),$(HOST),$(shell ansible-inventory --list 2>/dev/null | python3 -c "import sys,json; h=json.load(sys.stdin).get('_meta',{}).get('hostvars',{}); print(next(iter(h)) if len(h)==1 else '')" 2>/dev/null))
HOST_GUARD = test -n "$(EFFECTIVE_HOST)" || { echo "ERROR: could not determine HOST (no single managed host); pass HOST=<hostname>."; exit 1; }

# Vault filename for vault-view / vault-edit (empty => view both files, edit vault.yml)
FILE ?=

# Focused-deploy tag(s) for deploy / dry-run (comma-separated)
TAGS ?=

# Public targets, listed by `make help`. Internal install/agent helpers
# (ensure-*, keychain-*, agent-needed, agent-fallback, agent-load, agent-check)
# are deliberately absent: they are only invoked by `install` and the agent
# fallback.
.PHONY: help install \
        agent-setup \
        vault-init host-init vault-edit vault-view \
        lint dry-run deploy host-bootstrap \
        list print gpu-bench

help: ## List targets and overridable variables
	@printf '\nUsage: make <target> [VAR=value ...]\n\n'
	@awk 'BEGIN {FS = ":.*?## "} \
		/^[a-zA-Z0-9_-]+:.*?## / { printf "  \033[36m%-23s\033[0m %s\n", $$1, $$2 }' \
		$(MAKEFILE_LIST)
	@printf '\n\033[1mVariables (override on the command line)\033[0m\n'
	@printf '  \033[36m%-23s\033[0m %s\n' \
		'HOST'          'per-host target for print/vault-* (auto-detected when one host)' \
		'FILE'          'vault file for vault-view/vault-edit, e.g. FILE=vault_managed.yml' \
		'TAGS'          'focused tags for deploy/dry-run, e.g. TAGS=traefik,postgres' \
		'FLUSH'         'set FLUSH=1 on deploy to bypass the 24h fact cache'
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
KEYCHAIN_BIN     ?= $(HOME)/.local/bin/keychain
KEYCHAIN_ASSET   := $(HOME)/.cache/docker-stack-iac/keychain-$(KEYCHAIN_VERSION).pyz
# Start (or reuse) the Keychain agent in the CURRENT shell; --eval prints the
# SSH_AUTH_SOCK / SSH_AGENT_PID exports on stdout (banner goes to stderr).
KEYCHAIN_AGENT   := eval "$$($(KEYCHAIN_BIN) agent start --eval --quiet 2>/dev/null)"
AGENT_ENV        := $(HOME)/.cache/docker-stack-iac/agent.env

# (internal) download the pinned Keychain asset into the fixed cache path
keychain-fetch:
	@set -e; \
	if [ -f "$(KEYCHAIN_ASSET)" ] \
	   && printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_ASSET)" | sha256sum -c - >/dev/null 2>&1; then \
		exit 0; \
	fi; \
	mkdir -p "$(dir $(KEYCHAIN_ASSET))"; \
	echo "downloading keychain $(KEYCHAIN_VERSION)..."; \
	if ! curl -fsSL -o "$(KEYCHAIN_ASSET).tmp" \
	     "https://github.com/danielrobbins/keychain/releases/download/$(KEYCHAIN_VERSION)/keychain-$(KEYCHAIN_VERSION).pyz"; then \
		rm -f "$(KEYCHAIN_ASSET).tmp"; \
		echo "ERROR: failed to download Keychain v$(KEYCHAIN_VERSION)."; \
		echo "Download it manually to $(KEYCHAIN_ASSET) and re-run."; \
		exit 1; \
	fi; \
	mv "$(KEYCHAIN_ASSET).tmp" "$(KEYCHAIN_ASSET)"

# (internal) verify the pinned Keychain asset SHA256 (no install)
keychain-verify: keychain-fetch
	@printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_ASSET)" | sha256sum -c -
	@echo "keychain pin OK: v$(KEYCHAIN_VERSION)"

# (internal) ensure Keychain 3 is installed at the pinned version
ensure-keychain: keychain-fetch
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
install: ensure-sshpass ensure-keychain ## Install toolchain + collections + control-node dependencies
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
	ansible-galaxy install -r requirements.yml

# (internal) Exit 0 when a configured private key has unsafe permissions (group/
# other bits set, e.g. 0777), i.e. OpenSSH would refuse it; exit 1 otherwise.
# Reads the decrypted key paths from the inventory.
agent-needed:
	@ansible-inventory --list 2>/dev/null | python3 -c "import json,os,sys; d=json.load(sys.stdin); vs=d.get('_meta',{}).get('hostvars',{}); ks={os.path.expanduser(h.get(v)) for h in vs.values() for v in ('vault_ansible_ssh_private_key_file','vault_admin_ssh_private_key_file','vault_root_ssh_private_key_file') if h.get(v)}; sys.exit(0 if any(os.path.isfile(k) and (os.stat(k).st_mode & 0o077) for k in ks) else 1)" 2>/dev/null

# (internal) Activate the Keychain ssh-agent only when the control node needs it,
# and export its socket into AGENT_ENV for the deploy recipe to source. With safe
# key permissions the key files are used directly (no agent needed).
agent-fallback:
	@set -e; \
	rm -f "$(AGENT_ENV)"; \
	if [ -n "$${SSH_AUTH_SOCK:-}" ]; then \
		echo "ssh-agent already configured (SSH_AUTH_SOCK set)"; exit 0; \
	fi; \
	if ! $(MAKE) --no-print-directory agent-needed >/dev/null 2>&1; then \
		echo "ssh-agent fallback not needed (private keys have safe permissions)"; exit 0; \
	fi; \
	echo "unsafe private-key permissions detected; starting Keychain ssh-agent"; \
	$(MAKE) --no-print-directory ensure-keychain; \
	eval "$$($(KEYCHAIN_BIN) agent start --eval --quiet 2>/dev/null)"; \
	echo "export SSH_AUTH_SOCK='$$SSH_AUTH_SOCK'" > "$(AGENT_ENV)"; \
	ansible-playbook playbooks/ssh_agent_load.yml

agent-setup: ensure-keychain ## Append Keychain agent startup to ~/.bashrc (idempotent)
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

# (internal) Load the connection keys into the Keychain ssh-agent
agent-load: vault-init ensure-keychain
	@$(KEYCHAIN_AGENT); \
	ansible-playbook playbooks/ssh_agent_load.yml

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

vault-init: ## One-time: generate vault password (idempotent, auto-generates if missing)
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

host-init: vault-init ## Create an encrypted per-host vault from the example (HOST=<hostname>)
	@$(HOST_GUARD); \
	mkdir -p inventory/host_vars/$(EFFECTIVE_HOST); \
	if [ ! -s inventory/host_vars/$(EFFECTIVE_HOST)/vault.yml ]; then \
		ansible-vault encrypt --output=inventory/host_vars/$(EFFECTIVE_HOST)/vault.yml $(VAULT_EXAMPLE); \
		echo "encrypted vault created: inventory/host_vars/$(EFFECTIVE_HOST)/vault.yml (fill via 'make vault-edit HOST=$(EFFECTIVE_HOST)')"; \
	else \
		echo "vault file exists: inventory/host_vars/$(EFFECTIVE_HOST)/vault.yml"; \
	fi

vault-edit: vault-init ## Edit a per-host vault file, plaintext auto-encrypted first (HOST=, FILE=)
	@$(HOST_GUARD); \
	f="inventory/host_vars/$(EFFECTIVE_HOST)/$(if $(FILE),$(FILE),vault.yml)"; \
	if [ ! -f "$$f" ]; then echo "No such vault file: $$f" >&2; exit 1; fi; \
	if grep -q 'ANSIBLE_VAULT' "$$f"; then :; else \
		echo "Encrypting plaintext $$f before editing..."; \
		ansible-vault encrypt "$$f"; \
	fi; \
	ansible-vault edit "$$f"

vault-view: vault-init ## View decrypted per-host vault file(s) (HOST=, FILE=; default both)
	@$(HOST_GUARD); \
	for f in $(if $(FILE),$(FILE),vault.yml vault_managed.yml); do \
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

lint: vault-init ## Syntax-check + ansible-lint all playbooks
	ansible-playbook --syntax-check playbooks/site.yml
	ansible-playbook --syntax-check playbooks/bootstrap.yml
	ansible-playbook --syntax-check playbooks/ssh_agent_load.yml
	ansible-playbook --syntax-check playbooks/gpu_bench.yml
	ansible-playbook --syntax-check playbooks/list.yml
	ansible-lint playbooks/site.yml playbooks/bootstrap.yml playbooks/ssh_agent_load.yml playbooks/gpu_bench.yml playbooks/list.yml

dry-run: vault-init agent-fallback ## Dry-run (--check --diff); optional TAGS=... (e.g. TAGS=docker)
	@set -e; if [ -f "$(AGENT_ENV)" ]; then . "$(AGENT_ENV)"; fi; \
	ansible-playbook playbooks/site.yml --check --diff $(if $(TAGS),--tags $(TAGS))

deploy: vault-init agent-fallback ## Bootstrap the accounts, then full baseline deploy; TAGS=... focuses; FLUSH=1 bypasses the fact cache
	@set -e; if [ -f "$(AGENT_ENV)" ]; then . "$(AGENT_ENV)"; fi; \
	ansible-playbook playbooks/bootstrap.yml; \
	ansible-playbook playbooks/site.yml $(if $(FLUSH),--flush-cache) $(if $(TAGS),--tags $(TAGS))

# Bootstrap only (idempotent): create the ansible service account and any
# configured admin account, without running the site deploy.
host-bootstrap: vault-init agent-fallback ## Create the ansible service account on each host (bootstrap.yml)
	@set -e; if [ -f "$(AGENT_ENV)" ]; then . "$(AGENT_ENV)"; fi; \
	ansible-playbook playbooks/bootstrap.yml

# ------------------------------------------------------------------------------
# Operations
# ------------------------------------------------------------------------------

list: vault-init ## List deployed web UI URLs and login usernames
	@log=$$(mktemp); \
	if ansible-playbook playbooks/list.yml >"$$log" 2>&1; then \
		cat .ansible_cache/endpoints.txt; \
	else \
		cat "$$log"; rm -f "$$log"; exit 1; \
	fi; \
	rm -f "$$log"

print: vault-init ## Print resolved per-host vars (HOST=; auto-detected)
	@$(HOST_GUARD); \
	ansible-inventory --host $(EFFECTIVE_HOST) --yaml

gpu-bench: vault-init agent-fallback ## Benchmark GPU paths of the hwaccel containers (opt-in, serial)
	@set -e; if [ -f "$(AGENT_ENV)" ]; then . "$(AGENT_ENV)"; fi; \
	ansible-playbook playbooks/gpu_bench.yml
