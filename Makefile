SHELL := /bin/bash

SUPPORTED_MAKE_VARS := ANSIBLE_PYTHON ANSIBLE_VAULT_PASSWORD_FILE ANS_PLAY ARCHIVE CURDIR DEPLOY_ARG DEPLOY_GROUP DEPLOY_HOSTS DEPLOY_LIST EFFECTIVE_HOST FORCE FORCE_PRUNE HELP_TARGETS HOME HOST HOST_ARG HOST_GUARD HOST_LIST HOST_LITERAL_BAD HOST_RETURNED_VAULT_KEYS HOST_SINGLE_GUARD INV INVENTORY_HOST_COUNT IP KEYCHAIN_AGENT KEYCHAIN_ASSET KEYCHAIN_BIN KEYCHAIN_CACHE KEYCHAIN_PIN KEYCHAIN_SHA256 KEYCHAIN_URL KEYCHAIN_VERSION MAKE MAKECMDGOALS MAKEFILE_LIST ONLY PASSPHRASE REFRESH ROTATE_APPLY ROTATE_POSITIONAL ROTATE_SECRETS SECRET SHELL SSHPASS_BIN SSH_AGENT_ENV SSH_AGENT_FORCE SSH_AGENT_LOAD_PLAYBOOK SSH_AGENT_PREPARE SSH_AGENT_PROBE SSH_AGENT_RUN TAGS TAGS_ARG VAULT_EXAMPLE VAULT_PASSWORD_HINT comma key mktemp secret v
UNKNOWN_MAKE_VARS := $(filter-out $(SUPPORTED_MAKE_VARS),$(foreach v,$(.VARIABLES),$(if $(filter command line,$(origin $(v))),$(v))))
ifneq ($(UNKNOWN_MAKE_VARS),)
$(error unsupported variable(s): $(UNKNOWN_MAKE_VARS))
endif

.DEFAULT_GOAL := help

export ANSIBLE_VAULT_PASSWORD_FILE ?= $(HOME)/.config/projects/docker-stack-iac/ansible_vault_password
VAULT_EXAMPLE := inventory/host_vars/example/vault.yml.example

ANS_PLAY := ansible-playbook
ANSIBLE_PYTHON := $(shell head -1 "$$(command -v $(ANS_PLAY) 2>/dev/null)" 2>/dev/null | sed -n 's/^#!//p')
INV      ?= inventory/hosts.yml

VAULT_PASSWORD_HINT := ERROR: Ansible Vault cannot decrypt this file - the password in $(ANSIBLE_VAULT_PASSWORD_FILE) is missing or incorrect. Restore the original password, or re-encrypt the vault file with the current one.

HOST ?=
FORCE ?=
FORCE_PRUNE := $(if $(filter dry-run,$(MAKECMDGOALS)),0,1)

comma := ,
HOST_LITERAL_BAD = $(strip $(findstring *,$(HOST))$(findstring ?,$(HOST))$(findstring [,$(HOST))$(findstring ],$(HOST))$(findstring !,$(HOST))$(findstring :,$(HOST)))
$(if $(HOST_LITERAL_BAD),$(error HOST must be comma-separated literal host names (no Ansible pattern syntax); got '$(HOST)'))
$(if $(word 2,$(HOST)),$(error HOST must be comma-separated literal host names (no spaces); got '$(HOST)'))
HOST_LIST = $(strip $(subst $(comma), ,$(HOST)))
HOST_ARG = $(if $(HOST),--limit '$(HOST):localhost',)
HOST_SINGLE_GUARD = test "$$(printf '%s' '$(HOST_LIST)' | wc -w)" -le 1 || { echo "ERROR: this target needs exactly one HOST; got '$(HOST)'." >&2; exit 2; }
DEPLOY_GROUP := docker_hosts
DEPLOY_HOSTS  = $(if $(HOST),$(HOST),$(shell python3 $(CURDIR)/scripts/deploy_hosts.py $(INV) $(DEPLOY_GROUP) 2>/dev/null))
DEPLOY_ARG    = $(if $(DEPLOY_HOSTS),--limit '$(DEPLOY_HOSTS):localhost',)
DEPLOY_LIST   = $(strip $(subst $(comma), ,$(DEPLOY_HOSTS)))

INVENTORY_HOST_COUNT = $(or $(shell ansible-inventory -i $(INV) --list 2>/dev/null | python3 -c 'import sys,json; print(len(json.load(sys.stdin).get("_meta",{}).get("hostvars",{}) or {}))' 2>/dev/null),0)
EFFECTIVE_HOST = $(if $(HOST),$(HOST),$(shell ansible-inventory -i $(INV) --list 2>/dev/null | python3 -c 'import sys,json; h=list(json.load(sys.stdin).get("_meta",{}).get("hostvars",{}) or {}); print(h[0] if len(h)==1 else "")' 2>/dev/null))
HOST_GUARD = test -n "$(EFFECTIVE_HOST)" || { echo "ERROR: could not determine HOST: $(INV) does not hold exactly one host; pass HOST=<hostname>." >&2; exit 1; }

IP ?=

$(foreach v,HOST IP,$(if $(filter environment,$(origin $(v))),$(warning $(v) is inherited from the environment; pass $(v)=... explicitly if unintended)))

TAGS ?=
TAGS_ARG = $(if $(TAGS),--tags $(TAGS),)

REFRESH ?=
HOST_RETURNED_VAULT_KEYS := vault_netbox_api_token vault_shumoku_netbox_api_token vault_remnawave_api_token vault_grafana_service_admin_access_token vault_jellyfin_api_key vault_bazarr_api_key vault_sabnzbd_api_key vault_homarr_api_key vault_immich_homarr_api_key vault_komga_homarr_api_key vault_seerr_homarr_api_key vault_autobrr_homarr_api_key vault_audiobookshelf_homarr_api_key vault_changedetection_homarr_api_key vault_nextcloud_homarr_app_password vault_bindery_abs_homarr_api_key vault_bindery_cwa_homarr_api_key

HELP_TARGETS := install prep edit view rotate set \
                deploy list restore dry-run \
                print \
                help

.PHONY: help install \
        vault-init prep hostkeys edit view \
        dry-run deploy list print restore

.PHONY: ensure-sshpass ensure-keychain keychain-fetch verify-keychain-pin \
        ensure-ansible-collections \
        agent-needed agent-fallback agent-ensure agent-load agent-check lint

help: ## Show this help
	@printf '\nUsage: make <target> [VAR=value ...]\n\n'
	@awk -v order="$(HELP_TARGETS)" 'BEGIN { FS=":.*?## "; n=split(order, a, " "); for (i=1;i<=n;i++) rank[a[i]]=i } \
		/^[a-zA-Z0-9_-]+:.*?## / { if ($$1 in rank) desc[$$1]=$$2 } \
		END { for (i=1;i<=n;i++) { t=a[i]; if (t in desc) printf "  \033[36m%-25s\033[0m %s\n", t, desc[t] } }' \
		$(MAKEFILE_LIST)
	@printf '\n'

SSHPASS_BIN ?= $(HOME)/.local/bin/sshpass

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

KEYCHAIN_PIN     := $(CURDIR)/keychain.pin
KEYCHAIN_VERSION := $(shell awk '!/^#/ && NF {print $$1; exit}' $(KEYCHAIN_PIN))
KEYCHAIN_SHA256  := $(shell awk '!/^#/ && NF {print $$2; exit}' $(KEYCHAIN_PIN) | sed 's/^sha256://')
KEYCHAIN_URL     ?= https://github.com/danielrobbins/keychain/releases/download/$(KEYCHAIN_VERSION)/keychain-$(KEYCHAIN_VERSION).pyz
KEYCHAIN_BIN     ?= $(HOME)/.local/bin/keychain
KEYCHAIN_CACHE   ?= $(HOME)/.cache/docker-stack-iac
KEYCHAIN_ASSET   := $(KEYCHAIN_CACHE)/keychain-$(KEYCHAIN_VERSION).pyz
KEYCHAIN_AGENT   := eval "$$($(KEYCHAIN_BIN) agent start --eval --quiet 2>/dev/null)"

SSH_AGENT_ENV   ?= $(HOME)/.cache/iac/ssh-agent.env
SSH_AGENT_RUN   ?= $(CURDIR)/scripts/run-with-ssh-agent.sh
export SSH_AGENT_ENV
export SSH_AGENT_KEYCHAIN_BIN  := $(KEYCHAIN_BIN)
export SSH_AGENT_ANS_PLAY      := $(ANS_PLAY)
export SSH_AGENT_INVENTORY     := $(INV)
export SSH_AGENT_LOAD_PLAYBOOK := playbooks/ssh_agent_load.yml

SSH_AGENT_PROBE := ansible-inventory -i $(INV) --list 2>/dev/null | python3 -c "import json,os,sys; vs=json.load(sys.stdin).get('_meta',{}).get('hostvars',{}); ks={os.path.expanduser(p) for h in vs.values() for i in (h.get('users') or {}).values() for p in [(((i or {}).get('ssh') or {}).get('private_key') or '')] if p}; sys.exit(0 if any(os.path.isfile(k) and (os.stat(k).st_mode & 0o077) for k in ks) else 1)"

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

verify-keychain-pin: keychain-fetch
	@printf '%s  %s\n' "$(KEYCHAIN_SHA256)" "$(KEYCHAIN_ASSET)" | sha256sum -c -
	@echo "keychain pin OK: v$(KEYCHAIN_VERSION)"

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

install: ensure-sshpass ensure-keychain ## Install the pinned toolchain, Ansible collections and control-node dependencies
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

ensure-ansible-collections:
	@ansible-galaxy collection install -r requirements.yml

agent-needed: vault-init
	@$(SSH_AGENT_PROBE)

agent-fallback: ensure-keychain
	$(SSH_AGENT_PREPARE)

agent-ensure: ensure-keychain
	$(SSH_AGENT_PREPARE)
agent-ensure: SSH_AGENT_FORCE := 1

agent-load: vault-init ensure-keychain
	@$(KEYCHAIN_AGENT); \
	$(ANS_PLAY) -i $(INV) playbooks/ssh_agent_load.yml

agent-check: ensure-keychain
	@$(KEYCHAIN_AGENT); \
	if ssh-add -l >/dev/null 2>&1; then \
		echo "ssh-agent: identities loaded"; \
	else \
		echo "ERROR: the Keychain ssh-agent has no identities loaded."; \
		echo "Load the connection keys with: make agent-load"; \
		exit 1; \
	fi

vault-init:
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

prep: vault-init ## Scaffold a host: inventory entry and host_vars pair; HOST=<host>, IP=<address>, FORCE=1 overwrites
	@$(HOST_SINGLE_GUARD); \[ -e $(INV) ] || { python3 $(CURDIR)/scripts/render_clean_template.py inventory/hosts.yml.example $(INV); echo "created $(INV) from example (comments stripped)"; }; \
	host="$(EFFECTIVE_HOST)"; \
	if [ -z "$$host" ] && [ "$(INVENTORY_HOST_COUNT)" -gt 1 ]; then \
		echo "ERROR: $(INV) holds $(INVENTORY_HOST_COUNT) hosts; pass HOST=<hostname>." >&2; exit 1; \
	fi; \
	[ -n "$$host" ] || host="docker-1"; \
	ip="$(IP)"; [ -n "$$ip" ] || ip="CHANGE_ME_HOST_IP"; \
	d="inventory/host_vars/$$host"; mkdir -p "$$d"; \
	if [ ! -s "$$d/main.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py --strip-blank-lines inventory/host_vars/example/main.yml "$$d/main.yml"; \
		echo "host config created: $$d/main.yml"; \
	else \
		echo "host config exists: $$d/main.yml"; \
	fi; \
	if [ ! -s "$$d/vault.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py --strip-blank-lines $(VAULT_EXAMPLE) "$$d/vault.yml"; \
		python3 $(CURDIR)/scripts/format_vault.py "$$d/vault.yml" "$(VAULT_EXAMPLE)"; \
		ansible-vault encrypt "$$d/vault.yml"; \
		echo "encrypted vault created: $$d/vault.yml"; \
	else \
		echo "vault file exists: $$d/vault.yml"; \
	fi; \
	if [ ! -s "$$d/apps.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py inventory/host_vars/example/apps.yml "$$d/apps.yml"; \
		echo "container config created: $$d/apps.yml"; \
	else \
		echo "container config exists: $$d/apps.yml"; \
	fi; \
	if [ -d inventory/host_vars/example/.config ]; then \
		mkdir -p "$$d/.config"; \
		for item in inventory/host_vars/example/.config/*; do \
			[ -e "$$item" ] || continue; \
			dest="$$d/.config/$$(basename "$$item")"; \
			if [ -e "$$dest" ]; then \
				echo "user config exists: $$dest"; \
			else \
				cp -R "$$item" "$$dest"; \
				echo "user config created: $$dest"; \
			fi; \
		done; \
	fi; \
	entry=$$(python3 $(CURDIR)/scripts/ensure_inventory_host.py $(INV) "$$host" --group docker_hosts --ansible-host "$$ip" $(if $(FORCE),--force)); \
	printf '%s\n' "$$entry"; \
	effective_host=$$(printf '%s\n' "$$entry" | sed -n 's/^effective ansible_host=//p'); \
	placeholders=$$( { ansible-vault view "$$d/vault.yml" 2>/dev/null || cat "$$d/vault.yml"; } | grep -c 'CHANGE_ME' || true); \
	printf '%s\n' \
		"" \
		"Scaffold ready: $(INV) (host $$host, ansible_host: $${effective_host:-unset}) + $$d/main.yml + $$d/vault.yml (encrypted)." \
		"Vault placeholders remaining: $$placeholders (every CHANGE_ME_* value is operator input that must be filled in;" \
		"generated values — keys, passwords, tokens — fill themselves on the first deploy)." \
		"  edit the vault: make edit HOST=$$host    verify: make print HOST=$$host"

edit: vault-init ## Edit a host vault, keys sorted; HOST=<host> required when the inventory has several hosts
	@$(HOST_SINGLE_GUARD); $(HOST_GUARD); \
	f="inventory/host_vars/$(EFFECTIVE_HOST)/vault.yml"; \
	if [ ! -f "$$f" ]; then echo "No such vault file: $$f" >&2; exit 1; fi; \
	if grep -q 'ANSIBLE_VAULT' "$$f"; then :; else \
		echo "Encrypting plaintext $$f before editing..."; \
		ansible-vault encrypt "$$f" >/dev/null; \
	fi; \
	python3 $(CURDIR)/scripts/edit_vault.py "$$f"

view: vault-init ## Print a host vault; HOST=<host> required when the inventory has several hosts
	@$(HOST_SINGLE_GUARD); $(HOST_GUARD); \
	for f in vault.yml; do \
		p="inventory/host_vars/$(EFFECTIVE_HOST)/$$f"; \
		printf '\n\033[1m== %s ==\033[0m\n' "$$p"; \
		if [ ! -f "$$p" ]; then echo "(missing)"; continue; fi; \
		if grep -q 'ANSIBLE_VAULT' "$$p"; then \
			ansible-vault view "$$p" 2>/dev/null \
				|| { printf '%s\n' "$(VAULT_PASSWORD_HINT)" >&2; exit 1; }; \
		else cat "$$p"; fi; \
	done

.PHONY: test
test: ## Run the unit tests for the control-node helpers
	pytest -q tests

lint: vault-init validate-knob-schema validate-knobs
	$(ANS_PLAY) --syntax-check playbooks/site.yml
	$(ANS_PLAY) --syntax-check playbooks/bootstrap.yml
	$(ANS_PLAY) --syntax-check playbooks/ssh_agent_load.yml
	$(ANS_PLAY) --syntax-check playbooks/gpu_bench.yml
	$(ANS_PLAY) --syntax-check playbooks/list.yml
	$(ANS_PLAY) --syntax-check playbooks/restore.yml
	$(ANS_PLAY) --syntax-check playbooks/grafana.yml
	$(ANS_PLAY) --syntax-check playbooks/host_keys.yml
	$(ANS_PLAY) --syntax-check playbooks/check_scrape_cadence.yml
	$(ANS_PLAY) --syntax-check playbooks/validate_knob_schema.yml
	$(ANS_PLAY) --syntax-check playbooks/validate_knobs.yml
	ansible-lint playbooks/*.yml
	python3 scripts/audit_example_knobs.py
	python3 scripts/rotate_vault.py --check-policy rotate_policy.yml
	python3 scripts/check_host_keys.py
	python3 scripts/check_list_meta.py
	python3 scripts/check_repo_privacy.py
	python3 scripts/check_script_modes.py
	gitleaks dir . --config .gitleaks.toml --no-banner --redact

.PHONY: rebuild-reset
rebuild-reset: vault-init
	@set -e; if [ -n "$(FORCE)" ]; then \
		echo "FORCE=1: a changed host key will be accepted, cached facts and generated state are dropped"; \
		rm -rf .cache/facts; \
		if [ "$(FORCE_PRUNE)" != "1" ]; then \
			echo "           leaving host-returned vault secrets untouched"; \
		else \
			hosts="$(DEPLOY_LIST)"; \
			set -- $$hosts; \
			if [ "$$#" -ne 1 ]; then \
				if [ "$$#" -eq 0 ]; then \
					echo "ERROR: FORCE=1 could not resolve a deployable host from $(INV) (every host is is_test_host: true or the inventory is empty); pass HOST=<name>." >&2; \
				else \
					echo "ERROR: FORCE=1 requires a single HOST=<name> to prune host-returned vault secrets (the selection has $$# hosts)." >&2; \
				fi; \
				exit 1; \
			fi; \
			host="$$1"; \
			if ! ansible-inventory -i $(INV) --list 2>/dev/null | H="$$host" python3 -c 'import json,os,sys; h=json.load(sys.stdin).get("_meta",{}).get("hostvars",{}); sys.exit(0 if os.environ["H"] in h else 1)'; then \
				echo "ERROR: FORCE=1 HOST=$$host is not an exact inventory host." >&2; exit 1; \
			fi; \
			vault="inventory/host_vars/$$host/vault.yml"; \
			if [ -f "$$vault" ]; then \
				python3 scripts/prune_rebuild_secrets.py "$$vault" \
					--backup-dir "backup/vaults/$$host" \
					$(foreach key,$(HOST_RETURNED_VAULT_KEYS),--key $(key)); \
			else \
				echo "           no vault at $$vault; nothing to prune"; \
			fi; \
		fi; \
	fi

.PHONY: hostkeys
hostkeys: vault-init
	@set -e; \
	nh="$(HOME)/.ssh/known_hosts"; mkdir -p "$$(dirname "$$nh")"; tmp=$$(mktemp); targets=$$(mktemp); tsv=$$(mktemp); pub=$$(mktemp); failures=0; \
	trap 'rm -f "$$tmp" "$$targets" "$$tsv" "$$pub"' EXIT; \
	if [ -f "$$nh" ]; then cp "$$nh" "$$tmp"; else : > "$$tmp"; fi; \
	$(ANS_PLAY) -i $(INV) playbooks/host_keys.yml -e host_keys_out="$$targets" -e host_keys_hosts='$(DEPLOY_HOSTS)' >/dev/null; \
	python3 -c 'import json,sys; [print("{}\t{}\t{}".format(t["name"],t["host"],t["port"])) for t in json.load(open(sys.argv[1]))]' "$$targets" > "$$tsv"; \
	mv "$$tsv" "$$targets"; \
	test -s "$$targets" || { echo "ERROR: no hosts resolved from the inventory."; exit 1; }; \
	while IFS=$$'\t' read -r name host port; do \
		[ -n "$$name" ] || continue; \
		echo "host key: $$name ($$host:$$port)"; \
		keys=""; \
		for attempt in 1 2 3 4 5; do \
			keys="$$(ssh-keyscan -T 5 -p "$$port" "$$host" 2>/dev/null | awk '$$2 ~ /^(ssh|ecdsa)-/')" || true; \
			[ -n "$$keys" ] && break; \
			[ "$$attempt" -eq 5 ] || sleep 2; \
		done; \
		if [ -z "$$keys" ]; then \
			echo "ERROR: ssh-keyscan returned no host key for $$host:$$port; entry left unchanged" >&2; failures=1; continue; \
		fi; \
		if [ "$$port" = "22" ]; then key="$$host"; else key="[$$host]:$$port"; fi; \
		old=$$(ssh-keygen -F "$$key" -f "$$tmp" 2>/dev/null | tr -d '\r' | awk '!/^#/ && NF {print $$2" "$$3}' | sort -u); \
		new=$$(printf '%s\n' "$$keys" | tr -d '\r' | awk '{print $$2" "$$3}' | sort -u); \
	printf '%s\n' "$$keys" | awk '{print $$2" "$$3}' > "$$pub"; \
	ssh-keygen -lf "$$pub" 2>/dev/null | sed 's/^/  fingerprint: /' >&2 || true; \
		if [ -n "$$old" ] && [ -n "$$(comm -23 <(printf '%s\n' "$$old") <(printf '%s\n' "$$new"))" ]; then \
			if [ "$(FORCE)" != "1" ]; then \
				echo "ERROR: host key changed for $$key; verify the fingerprint, then re-run with FORCE=1" >&2; failures=1; continue; \
			fi; \
			echo "  changed: replacing the recorded key" >&2; \
		fi; \
		ssh-keygen -R "$$key" -f "$$tmp" >/dev/null 2>&1 || true; \
		printf '%s\n' "$$keys" >> "$$tmp"; \
	done < "$$targets"; \
	chmod 600 "$$tmp"; mv "$$tmp" "$$nh"; \
	[ "$$failures" -eq 0 ] || { echo "some host keys were not refreshed; known_hosts updated for the rest" >&2; exit 1; }; \
	echo "host keys refreshed in $$nh"


dry-run: vault-init rebuild-reset validate-knobs agent-fallback ## Preview the deploy with --check --diff; HOST=<hosts>, TAGS=<tags>
	@test -n "$(DEPLOY_HOSTS)" || { echo "ERROR: every host is is_test_host: true; pass HOST=<name> to target a test host deliberately." >&2; exit 1; }
	@if [ -n "$(REFRESH)" ]; then $(MAKE) --no-print-directory hostkeys INV="$(INV)" HOST="$(HOST)"; fi
	$(SSH_AGENT_RUN) $(ANS_PLAY) -i $(INV) playbooks/site.yml --check --diff $(DEPLOY_ARG) $(TAGS_ARG)

deploy: vault-init rebuild-reset hostkeys validate-knobs agent-fallback ## Bootstrap the accounts, then apply the full baseline; HOST=<hosts>, TAGS=<tags>, FORCE=1 after a rebuild; skips is_test_host: true hosts unless HOST is given
	@test -n "$(DEPLOY_HOSTS)" || { echo "ERROR: every host is is_test_host: true; pass HOST=<name> to target a test host deliberately." >&2; exit 1; }
	@set -e; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) -i $(INV) playbooks/bootstrap.yml $(DEPLOY_ARG); \
	$(SSH_AGENT_RUN) $(ANS_PLAY) -i $(INV) playbooks/site.yml $(DEPLOY_ARG) $(TAGS_ARG)

list: vault-init ## List the deployed web UIs, usernames and password hints; HOST=<host>
	@log=$$(mktemp); \
	trap 'rm -f "$$log"' EXIT; \
	if $(SSH_AGENT_RUN) $(ANS_PLAY) -i $(INV) playbooks/list.yml $(HOST_ARG) >"$$log" 2>&1; then \
		cat .cache/endpoints.txt; \
	else \
		cat "$$log"; exit 1; \
	fi

print: vault-init ## Print a host's resolved variables, including decrypted vault values; HOST=<host>
	@$(HOST_SINGLE_GUARD); $(HOST_GUARD); \
	ansible-inventory -i $(INV) --host $(EFFECTIVE_HOST) --yaml


restore: vault-init agent-fallback ## Restore volumes, databases and GitLab from a borg-ui archive; ARCHIVE=<name>, ONLY=<list>, PASSPHRASE=<pass>
	@ARCHIVE="$(ARCHIVE)" ONLY="$(ONLY)" RESTORE_PASSPHRASE="$(PASSPHRASE)" \
	$(SSH_AGENT_RUN) $(ANS_PLAY) -i $(INV) playbooks/restore.yml $(DEPLOY_ARG)

.PHONY: validate-knob-schema
validate-knob-schema: vault-init
	$(ANS_PLAY) -i localhost, -c local playbooks/validate_knob_schema.yml

.PHONY: validate-knobs
validate-knobs: vault-init validate-knob-schema
	@if [ -f $(INV) ]; then $(ANS_PLAY) -i $(INV) playbooks/validate_knobs.yml; else echo "validate-knobs: $(INV) missing, skipped"; fi

SECRET ?=
ROTATE_POSITIONAL := $(filter-out rotate,$(MAKECMDGOALS))
ROTATE_SECRETS := $(strip $(subst $(comma), ,$(SECRET)) $(ROTATE_POSITIONAL))
ifneq ($(filter rotate,$(MAKECMDGOALS)),)
$(foreach secret,$(ROTATE_POSITIONAL),$(eval $(secret):; @:))
endif
ROTATE_APPLY := deploy
POLICY := rotate_policy.yml

.PHONY: rotate
rotate: vault-init ## Rotate eligible vault secrets per rotate_policy.yml; make rotate <SECRET>... HOST=<host> (default: all eligible)
	@set -e; hosts="$(strip $(subst $(comma), ,$(DEPLOY_HOSTS)))"; set -- $$hosts; if [ "$$#" -ne 1 ]; then echo "ERROR: rotate needs exactly one HOST; pass HOST=<host>." >&2; exit 2; fi; host="$$1"; \
	python3 $(CURDIR)/scripts/rotate_vault.py "inventory/host_vars/$$host/vault.yml" \
		--policy "$(POLICY)" \
		--backup-dir "backup/vaults/$$host" \
		--host "$$host" \
		--inventory "$(INV)" \
		$(if $(ROTATE_SECRETS),--keys "$(ROTATE_SECRETS)") \
		--apply "$(MAKE) --no-print-directory $(ROTATE_APPLY) HOST=$$host"

SET_APPLY := deploy
SET_POSITIONAL := $(if $(filter set,$(MAKECMDGOALS)),$(filter-out set,$(MAKECMDGOALS)),)
SET_SECRETS := $(strip $(subst $(comma), ,$(SECRET)) $(SET_POSITIONAL))
ifneq ($(filter set,$(MAKECMDGOALS)),)
$(foreach secret,$(SET_POSITIONAL),$(eval $(secret):; @:))
endif

.PHONY: set
set: vault-init ## Set vault secrets from hidden input, then apply; make set <VAULT>... HOST=<host>
	@set -e; hosts="$(strip $(subst $(comma), ,$(DEPLOY_HOSTS)))"; set -- $$hosts; if [ "$$#" -ne 1 ]; then echo "ERROR: set needs exactly one HOST; pass HOST=<host>." >&2; exit 2; fi; host="$$1"; \
	python3 $(CURDIR)/scripts/set_vault_secret.py "inventory/host_vars/$$host/vault.yml" \
		--policy "$(POLICY)" \
		--backup-dir "backup/vaults/$$host" \
		--host "$$host" \
		--inventory "$(INV)" \
		--keys "$(SET_SECRETS)" \
		--apply "$(MAKE) --no-print-directory $(SET_APPLY) HOST=$$host"
