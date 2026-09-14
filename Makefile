SHELL := /bin/bash
.DEFAULT_GOAL := help

# ==============================================================================
# ansible-docker-stack-deployer convenience wrapper
# ==============================================================================

# Ansible vault password file lives OUTSIDE the repo (never committed).
# Generated idempotently by 'ans-vault-init'; legacy location (~/.ansible/vault_pass)
# is migrated on first run so existing encrypted vaults keep working.
VAULT_PASS := $(HOME)/.config/projects/ansible-docker-stack-deployer/vault_pass
LEGACY_VAULT_PASS := $(HOME)/.ansible/vault_pass
VAULT_EXAMPLE := inventory/host_vars/vault.yml.example

# Per-host vault target (HOST=<alias>, e.g. HOST=localhost)
HOST ?= local_node_01

# Focused-deploy tag(s) for ans-tags / ans-check / ans-flush (comma-separated)
TAGS ?=

export ANSIBLE_VAULT_PASSWORD_FILE := $(VAULT_PASS)

.PHONY: help \
        ans-vault-init ans-vault-new ans-vault-edit ans-vault-view ans-vault-rekey \
        ans-deps ans-deps-pip ans-lint ans-check \
        ans-site ans-tags ans-system ans-docker ans-db ans-infra \
        ans-productivity ans-dev ans-hms ans-backup \
        ans-creds ans-flush ans-vars ans-tags-list ans-ping \
        clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-16s\033[0m %s\n", $$1, $$2}'

# -------------------------------------------------------------- Vault ----

ans-vault-init: ## One-time: generate vault password (idempotent, auto-generates if missing)
	@mkdir -p $(dir $(VAULT_PASS))
	@if [ ! -s $(VAULT_PASS) ]; then \
		if [ -s $(LEGACY_VAULT_PASS) ]; then \
			cp $(LEGACY_VAULT_PASS) $(VAULT_PASS); \
			chmod 600 $(VAULT_PASS); \
			echo "vault password migrated: $(LEGACY_VAULT_PASS) -> $(VAULT_PASS)"; \
			if [ "$$(wc -c < $(VAULT_PASS))" -lt 44 ]; then \
				echo "WARN: migrated password is weak (< 44 bytes); rotate it via 'make ans-vault-rekey'"; \
			fi; \
		else \
			openssl rand -base64 32 > $(VAULT_PASS); \
			chmod 600 $(VAULT_PASS); \
			echo "vault password generated: $(VAULT_PASS) (BACK IT UP in a password manager)"; \
			test "$$(wc -c < $(VAULT_PASS))" -ge 44 || { echo "ERROR: vault password too weak"; exit 1; }; \
		fi; \
	else \
		echo "vault password exists: $(VAULT_PASS)"; \
	fi

ans-vault-rekey: ans-vault-init ## Re-encrypt all per-host vaults with a fresh strong password
	@openssl rand -base64 32 > $(VAULT_PASS).new
	@chmod 600 $(VAULT_PASS).new
	@for f in $$(find inventory/host_vars -type f -name 'vault*.yml'); do \
		ansible-vault rekey --new-vault-password-file $(VAULT_PASS).new "$$f" || exit 1; \
	done
	@mv $(VAULT_PASS).new $(VAULT_PASS)
	@echo "vault password rotated: $(VAULT_PASS) (BACK IT UP in a password manager)"

ans-vault-new: ans-vault-init ## Create an encrypted per-host vault from the example (HOST=<alias>)
	@mkdir -p inventory/host_vars/$(HOST)
	@if [ ! -s inventory/host_vars/$(HOST)/vault.yml ]; then \
		ansible-vault encrypt --output=inventory/host_vars/$(HOST)/vault.yml $(VAULT_EXAMPLE); \
		echo "encrypted vault created: inventory/host_vars/$(HOST)/vault.yml (fill via 'make ans-vault-edit HOST=$(HOST)')"; \
	else \
		echo "vault file exists: inventory/host_vars/$(HOST)/vault.yml"; \
	fi

ans-vault-edit: ans-vault-init ## Edit encrypted per-host vault (HOST=<alias>, default local_node_01)
	ansible-vault edit inventory/host_vars/$(HOST)/vault.yml

ans-vault-view: ans-vault-init ## View decrypted per-host vault (read-only) (HOST=<alias>, default local_node_01)
	ansible-vault view inventory/host_vars/$(HOST)/vault.yml

# --------------------------------------------- Dependencies & quality ----

ans-deps: ## Install collections from requirements.yml
	ansible-galaxy install -r requirements.yml

ans-deps-pip: ## Install pinned control-node Python deps (ansible-core) from requirements.txt
	python3 -m pip install -r requirements.txt

ans-lint: ans-vault-init ## Syntax-check site.yml + ansible-lint
	ansible-playbook --syntax-check site.yml
	ansible-lint site.yml

ans-check: ans-vault-init ## Dry-run (--check --diff), optional TAGS=... (e.g. TAGS=system)
	ansible-playbook site.yml --check --diff $(if $(TAGS),--tags $(TAGS))

# -------------------------------------------------------------- Deploy ----

ans-site: ans-vault-init ## Full baseline deploy (site.yml, phases 1-9)
	ansible-playbook site.yml

ans-tags: ans-vault-init ## Focused deploy by tag(s): make ans-tags TAGS=traefik,postgres
	@test -n "$(TAGS)" || { echo "ERROR: specify TAGS=<tags> (see 'make ans-tags-list')"; exit 1; }
	ansible-playbook site.yml --tags $(TAGS)

# Per-phase presets (equivalent to 'make ans-tags TAGS=<phase>')
ans-system: ans-vault-init ## Deploy Phase 1 (system baseline)
	ansible-playbook site.yml --tags system
ans-docker: ans-vault-init ## Deploy Phase 2 (Docker Engine + networks)
	ansible-playbook site.yml --tags docker
ans-db: ans-vault-init ## Deploy Phase 3 (shared Postgres + Valkey)
	ansible-playbook site.yml --tags db
ans-infra: ans-vault-init ## Deploy Phase 4 (infra stacks)
	ansible-playbook site.yml --tags infra
ans-productivity: ans-vault-init ## Deploy Phase 5 (productivity stacks)
	ansible-playbook site.yml --tags productivity
ans-dev: ans-vault-init ## Deploy Phase 6 (dev tooling stacks)
	ansible-playbook site.yml --tags dev
ans-hms: ans-vault-init ## Deploy Phase 7 (HMS media stacks)
	ansible-playbook site.yml --tags hms
ans-backup: ans-vault-init ## Deploy Phase 8 (host-level backups)
	ansible-playbook site.yml --tags backup

# ---------------------------------------------------------- Operations ----

ans-creds: ans-vault-init ## Re-print Phase 9 auto-generated bootstrap credentials
	ansible-playbook site.yml --tags creds

ans-flush: ans-vault-init ## Bypass the 24h fact cache, optional TAGS=... (use after topology changes)
	ansible-playbook site.yml --flush-cache $(if $(TAGS),--tags $(TAGS))

ans-vars: ans-vault-init ## Print resolved per-host vars (HOST=<alias>, default local_node_01)
	ansible-inventory --host $(HOST) --yaml

ans-tags-list: ## List all component tags from roles and site.yml
	@grep -rhoE 'tags:[[:space:]]*\[[^]]*\]' roles site.yml 2>/dev/null \
		| grep -oE '[a-z][a-z0-9_]*' \
		| grep -v '^tags$$' \
		| sort -u

ans-ping: ans-vault-init ## Connectivity check of managed_nodes (ad-hoc; preflight auto-local not applied)
	ansible managed_nodes -m ping

# --------------------------------------------------------- Housekeeping ----

clean: ## Remove local fact cache and retry files
	rm -rf .ansible_cache
	rm -f *.retry