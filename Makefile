SHELL := /bin/bash
.DEFAULT_GOAL := help

export ANSIBLE_VAULT_PASSWORD_FILE := $(HOME)/.config/projects/docker-stack-iac/ansible_vault_password
VAULT_EXAMPLE := inventory/host_vars/example/vault.yml.example

ANS_PLAY := ansible-playbook
ANSIBLE_PYTHON := $(shell head -1 "$$(command -v $(ANS_PLAY) 2>/dev/null)" 2>/dev/null | sed -n 's/^#!//p')
INV      := inventory/hosts.yml

VAULT_PASSWORD_HINT := ERROR: Ansible Vault cannot decrypt this file - the password in $(ANSIBLE_VAULT_PASSWORD_FILE) is missing or incorrect. Restore the original password, or re-encrypt the vault file with the current one.

HOST ?=
EFFECTIVE_HOST = $(if $(HOST),$(HOST),$(shell ansible-inventory --list 2>/dev/null | python3 -c "import sys,json; h=json.load(sys.stdin).get('_meta',{}).get('hostvars',{}); print(next(iter(h)) if len(h)==1 else '')" 2>/dev/null))
HOST_GUARD = test -n "$(EFFECTIVE_HOST)" || { echo "ERROR: could not determine HOST (no single managed host); pass HOST=<hostname>."; exit 1; }

HOST_IP ?=

$(foreach v,HOST HOST_IP,$(if $(filter environment,$(origin $(v))),$(warning $(v) is inherited from the environment; pass $(v)=... explicitly if unintended)))

FILE ?=

TAGS ?=

PROVIDER ?= iptv-org

REFRESH ?=
REBUILD ?=
PRUNE_REBUILD_SECRETS ?= 1
REBUILD_BACKUP_DIR ?= backup/vaults
REBUILD_VAULT_KEYS := vault_netbox_api_token vault_remnawave_api_token vault_grafana_service_admin_access_token vault_jellyfin_api_key vault_bazarr_api_key vault_sabnzbd_api_key
KNOWN_HOSTS ?= $(HOME)/.ssh/known_hosts

HELP_TARGETS := install host-init host-bootstrap hostkey-init vault-init vault-edit vault-view \
                dry-run deploy discovery list print check-cadence bench restore iptv-playlists \
                help

.PHONY: help install \
        vault-init host-init hostkey-init vault-edit vault-view \
        dry-run deploy discovery host-bootstrap \
        list print check-cadence bench restore iptv-playlists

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
SSH_AGENT_KEY_VARS ?= host_iac_ssh_privkey_file host_admin_ssh_privkey_file host_root_ssh_privkey_file
export SSH_AGENT_ENV
export SSH_AGENT_KEYCHAIN_BIN  := $(KEYCHAIN_BIN)
export SSH_AGENT_ANS_PLAY      := $(ANS_PLAY)
export SSH_AGENT_INVENTORY     := $(INV)
export SSH_AGENT_LOAD_PLAYBOOK := playbooks/ssh_agent_load.yml

SSH_AGENT_PROBE := ansible-inventory -i $(INV) --list 2>/dev/null | SSH_AGENT_KEY_VARS="$(SSH_AGENT_KEY_VARS)" python3 -c "import json,os,sys; names=os.environ['SSH_AGENT_KEY_VARS'].split(); vs=json.load(sys.stdin).get('_meta',{}).get('hostvars',{}); ks={os.path.expanduser(h.get(v)) for h in vs.values() for v in names if h.get(v)}; sys.exit(0 if any(os.path.isfile(k) and (os.stat(k).st_mode & 0o077) for k in ks) else 1)"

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

check-nvml-tag: ## Verify the pinned nvidia_gpu_exporter publishes its -nvml image (needs network)
	python3 scripts/check_nvml_tag.py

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
	$(ANS_PLAY) playbooks/ssh_agent_load.yml

agent-check: ensure-keychain
	@$(KEYCHAIN_AGENT); \
	if ssh-add -l >/dev/null 2>&1; then \
		echo "ssh-agent: identities loaded"; \
	else \
		echo "ERROR: the Keychain ssh-agent has no identities loaded."; \
		echo "Load the connection keys with: make agent-load"; \
		exit 1; \
	fi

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

host-init: vault-init ## Scaffold host_vars/<HOST> + the inventory entry from the example (comment-free); HOST= (auto-detected, else docker-1), IP= (omitted => CHANGE_ME_HOST_IP), FORCE=1 replaces an existing entry
	@[ -e $(INV) ] || { python3 $(CURDIR)/scripts/render_clean_template.py inventory/hosts.yml.example $(INV); echo "created $(INV) from example (comments stripped)"; }; \
	host="$(HOST)"; [ -n "$$host" ] || host="$(EFFECTIVE_HOST)"; [ -n "$$host" ] || host="docker-1"; \
	ip="$(HOST_IP)"; [ -n "$$ip" ] || ip="CHANGE_ME_HOST_IP"; \
	d="inventory/host_vars/$$host"; mkdir -p "$$d"; \
	if [ ! -s "$$d/main.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py --strip-blank-lines inventory/host_vars/example/main.yml "$$d/main.yml"; \
		echo "host config created: $$d/main.yml"; \
	else \
		echo "host config exists: $$d/main.yml"; \
	fi; \
	if [ ! -s "$$d/vault.yml" ]; then \
		python3 $(CURDIR)/scripts/render_clean_template.py --strip-blank-lines $(VAULT_EXAMPLE) "$$d/vault.yml"; \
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
		"  edit the vault: make vault-edit HOST=$$host    verify: make print HOST=$$host"

vault-edit: vault-init ## Edit a per-host vault (keys re-sorted alphabetically; refuses a save when the vault changed during the edit; HOST=, FILE=)
	@$(HOST_GUARD); \
	f="inventory/host_vars/$(EFFECTIVE_HOST)/$(if $(FILE),$(FILE),vault.yml)"; \
	if [ ! -f "$$f" ]; then echo "No such vault file: $$f" >&2; exit 1; fi; \
	if grep -q 'ANSIBLE_VAULT' "$$f"; then :; else \
		echo "Encrypting plaintext $$f before editing..."; \
		ansible-vault encrypt "$$f" >/dev/null; \
	fi; \
	python3 $(CURDIR)/scripts/edit_vault.py "$$f"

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
	python3 scripts/check_host_keys.py
	python3 scripts/check_list_meta.py
	python3 scripts/check_repo_privacy.py
	python3 scripts/check_script_modes.py
	gitleaks dir . --config .gitleaks.toml --no-banner --redact

.PHONY: rebuild-reset
rebuild-reset: vault-init
	@set -e; if [ -n "$(REBUILD)" ]; then \
		echo "REBUILD=1: a changed host key will be accepted, cached facts and generated state are dropped"; \
		rm -rf .cache/facts; \
		if [ "$(PRUNE_REBUILD_SECRETS)" != "1" ]; then \
			echo "           PRUNE_REBUILD_SECRETS=$(PRUNE_REBUILD_SECRETS): leaving host-returned vault secrets untouched"; \
		else \
			host="$(EFFECTIVE_HOST)"; \
			if [ -z "$$host" ]; then \
				echo "ERROR: REBUILD=1 needs HOST=<name> to prune host-returned vault secrets (no single host in the inventory)." >&2; \
				exit 1; \
			fi; \
			if ! ansible-inventory --list 2>/dev/null | H="$$host" python3 -c 'import json,os,sys; h=json.load(sys.stdin).get("_meta",{}).get("hostvars",{}); sys.exit(0 if os.environ["H"] in h else 1)'; then \
				echo "ERROR: REBUILD=1 HOST=$$host is not an exact inventory host." >&2; exit 1; \
			fi; \
			vault="inventory/host_vars/$$host/vault.yml"; \
			if [ -f "$$vault" ]; then \
				python3 scripts/prune_rebuild_secrets.py "$$vault" \
					--backup-dir "$(REBUILD_BACKUP_DIR)/$$host" \
					$(foreach key,$(REBUILD_VAULT_KEYS),--key $(key)); \
			else \
				echo "           no vault at $$vault; nothing to prune"; \
			fi; \
		fi; \
	fi

.PHONY: hostkey-init
hostkey-init: vault-init ## Refresh every managed host's SSH host key in known_hosts (FORCE=1 or REBUILD=1 replaces a changed key)
	@set -e; \
	nh="$(KNOWN_HOSTS)"; mkdir -p "$$(dirname "$$nh")"; tmp=$$(mktemp); targets=$$(mktemp); tsv=$$(mktemp); pub=$$(mktemp); failures=0; \
	trap 'rm -f "$$tmp" "$$targets" "$$tsv" "$$pub"' EXIT; \
	if [ -f "$$nh" ]; then cp "$$nh" "$$tmp"; else : > "$$tmp"; fi; \
	$(ANS_PLAY) playbooks/host_keys.yml -e host_keys_out="$$targets" >/dev/null; \
	python3 -c 'import json,sys; [print("{}\t{}\t{}".format(t["name"],t["host"],t["port"])) for t in json.load(open(sys.argv[1]))]' "$$targets" > "$$tsv"; \
	mv "$$tsv" "$$targets"; \
	test -s "$$targets" || { echo "ERROR: no hosts resolved from the inventory."; exit 1; }; \
	while IFS=$$'\t' read -r name host port; do \
		[ -n "$$name" ] || continue; \
		echo "host key: $$name ($$host:$$port)"; \
		if ! keys="$$(ssh-keyscan -T 5 -p "$$port" "$$host" 2>/dev/null)" || [ -z "$$keys" ]; then \
			echo "ERROR: ssh-keyscan returned no host key for $$host:$$port; entry left unchanged" >&2; failures=1; continue; \
		fi; \
		if [ "$$port" = "22" ]; then key="$$host"; else key="[$$host]:$$port"; fi; \
		old=$$(ssh-keygen -F "$$key" -f "$$tmp" 2>/dev/null | awk '!/^#/ && NF {print $$2" "$$3}' | sort); \
		new=$$(printf '%s\n' "$$keys" | awk '{print $$2" "$$3}' | sort); \
	printf '%s\n' "$$keys" | awk '{print $$2" "$$3}' > "$$pub"; \
	ssh-keygen -lf "$$pub" 2>/dev/null | sed 's/^/  fingerprint: /' >&2 || true; \
		if [ -n "$$old" ] && [ -n "$$(comm -23 <(printf '%s\n' "$$old") <(printf '%s\n' "$$new"))" ]; then \
			if [ "$(FORCE)" != "1" ] && [ "$(REBUILD)" != "1" ]; then \
				echo "ERROR: host key changed for $$key; verify the fingerprint, then re-run with FORCE=1 (or REBUILD=1 after a host rebuild)" >&2; failures=1; continue; \
			fi; \
			echo "  changed: replacing the recorded key" >&2; \
		fi; \
		ssh-keygen -R "$$key" -f "$$tmp" >/dev/null 2>&1 || true; \
		printf '%s\n' "$$keys" >> "$$tmp"; \
	done < "$$targets"; \
	chmod 600 "$$tmp"; mv "$$tmp" "$$nh"; \
	[ "$$failures" -eq 0 ] || { echo "some host keys were not refreshed; known_hosts updated for the rest" >&2; exit 1; }; \
	echo "host keys refreshed in $$nh"


dry-run: PRUNE_REBUILD_SECRETS := 0
dry-run: vault-init rebuild-reset validate-knobs agent-fallback ## Dry-run (--check --diff; TAGS=... focuses)
	@set -e; \
	if [ -n "$(REFRESH)" ]; then $(MAKE) --no-print-directory hostkey-init; fi; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/site.yml --check --diff $(if $(TAGS),--tags $(TAGS))

deploy: vault-init rebuild-reset hostkey-init validate-knobs agent-fallback ## Bootstrap the accounts, then full baseline deploy; TAGS=... focuses; FLUSH=1 bypasses the fact cache; REFRESH=1 refreshes host keys first; REBUILD=1 after a host rebuild
	@set -e; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/bootstrap.yml; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/site.yml $(if $(FLUSH),--flush-cache) $(if $(TAGS),--tags $(TAGS))

host-bootstrap: PRUNE_REBUILD_SECRETS := 0
host-bootstrap: vault-init rebuild-reset hostkey-init agent-fallback ## Create the iac automation account (bootstrap.yml); REFRESH=1 refreshes host keys first; REBUILD=1 after a host rebuild
	@set -e; \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/bootstrap.yml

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

check-cadence: vault-init agent-fallback ## Check every pushed exporter series is sampled fast enough for the rate() panels
	@$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/check_scrape_cadence.yml

bench: vault-init agent-fallback ## Benchmark GPU paths of the hwaccel containers, failing on a broken GPU (opt-in, serial); ALLOW_FAILURES=1 to only report
	@$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/gpu_bench.yml $(if $(ALLOW_FAILURES),-e gpu_bench_allow_failures=true)

iptv-metadata: ## Rebuild a provider's metadata.yml from the iptv-org API; PROVIDER=iptv-org
	$(HOST_GUARD)
	$(if $(ANSIBLE_PYTHON),$(ANSIBLE_PYTHON),python3) scripts/fetch_iptv_metadata.py \
		$(if $(EPG_SITES),--epg-sites "$(EPG_SITES)") \
		--out inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/$(PROVIDER)/metadata.yml

honk-routing: ## Generate the honk IPTV routing fragments; DEFAULTS=<openwrt 00-default-routing.dae> RESOLVE=1 follows one URL per host
	$(HOST_GUARD)
	@test -n "$(DEFAULTS)" || { echo "ERROR: DEFAULTS=<path to the openwrt 00-default-routing.dae> is required (it declares the country groups)."; exit 1; }
	$(if $(ANSIBLE_PYTHON),$(ANSIBLE_PYTHON),python3) scripts/build_iptv_routing.py \
		--metadata inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/$(PROVIDER)/metadata.yml \
		--defaults "$(DEFAULTS)" \
		--out inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/honk/22-iptv-routing.dae \
		$(if $(wildcard inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/honk/iptv-routing-exclude.txt),--exclude-hosts inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/honk/iptv-routing-exclude.txt,) \
		$(if $(filter 1,$(RESOLVE)),--resolve,)

iptv-playlists: ## Regenerate a provider's base/lineup playlists + EPG list; PROVIDER=iptv-org
	$(HOST_GUARD)
	$(if $(ANSIBLE_PYTHON),$(ANSIBLE_PYTHON),python3) scripts/build_iptv_playlists.py \
		--metadata inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/$(PROVIDER)/metadata.yml \
		--policy inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/$(PROVIDER)/playlist-policy.yml \
		--out-dir inventory/host_vars/$(EFFECTIVE_HOST)/.config/dispatcharr/$(PROVIDER) \
		--epg-out inventory/host_vars/$(EFFECTIVE_HOST)/.config/epg/channels.yml \
		--referer-map inventory/host_vars/$(EFFECTIVE_HOST)/.config/nginx-iptv/referers.yml

restore: vault-init agent-fallback ## Restore from a borg-ui archive (ARCHIVE=latest ONLY=comp1,comp2 PASSPHRASE=...)
	@ARCHIVE="$(ARCHIVE)" ONLY="$(ONLY)" RESTORE_PASSPHRASE="$(PASSPHRASE)" \
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/restore.yml

.PHONY: grafana
grafana: vault-init agent-fallback ## Ensure the Grafana automation SA+token, kiosk playlist, and correlations (API-driven)
	$(SSH_AGENT_RUN) $(ANS_PLAY) playbooks/grafana.yml

.PHONY: validate-knob-schema
validate-knob-schema: vault-init
	$(ANS_PLAY) -i localhost, -c local playbooks/validate_knob_schema.yml

.PHONY: validate-knobs
validate-knobs: vault-init validate-knob-schema
	@if [ -f $(INV) ]; then $(ANS_PLAY) -i $(INV) playbooks/validate_knobs.yml; else echo "validate-knobs: $(INV) missing, skipped"; fi
