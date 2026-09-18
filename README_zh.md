<div align="center">

# Ansible Docker Stack Deployer

简体中文 | [English](README.md)

面向 Debian 主机、用 Docker Compose 部署整套应用栈的 Ansible 控制节点

一个控制节点、多台主机、无需重复配置

[![License](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
</div>

---

## 项目简介

- **分层幂等部署**：一条 `ansible-playbook site.yml` 驱动九个阶段——系统基线、Docker 与网络、共享数据库、边缘基础设施、生产力、开发工具、媒体（HMS）、备份，以及最终的凭据汇总。
- **真实主机名清单**：主机以真实主机名寻址，但 `inventory/hosts.yml` 与每个真实的 `inventory/host_vars/<hostname>/` 目录均为本地文件（gitignore），仓库永不泄露网络拓扑。
- **仅从控制机执行**：playbook 始终在控制机驱动，所有被控主机经 SSH 访问——不存在本机执行模式。
- **凭据自助**：登录密码变量留空即自动生成，并在 Phase 9 汇总中打印一次。

---

## 1. 运行所需变量清单（Checklist）

所有变量位于 `inventory/host_vars/<hostname>/vault.yml`（加密；结构与说明见 `inventory/host_vars/example/vault.yml.example`）。真实主机名/IP 一律通过 `{{ vault_* }}` 引用。用户可配置的变量全部在 `host_vars/<hostname>/main.yml`（唯一 per-host 文件）；不再有 `group_vars/all`——SSH 密钥解析内部逻辑位于 `group_vars/managed_nodes/ssh.yml`（无需用户维护）。

### 核心（必填）

| 变量 | 用途 |
|---|---|
| `vault_sys_user` / `vault_sys_puid` / `vault_sys_pgid` | 部署的服务账号与容器 PUID/PGID |
| `vault_become_pass` | Ansible 在主机上提权用的 sudo 密码 |
| `vault_domain_name` | 经 Traefik 路由的基域名 |
| `vault_admin_email` | Let's Encrypt / ACME 联系邮箱及管理员邮箱（必填） |
| `vault_cloudflare_api_token` | Cloudflare DNS-01 token，用于自动签发 TLS |
| `vault_hosts` | 清单别名 → 真实主机名 + 管理 IP + SSH 公钥路径 |
| `vault_macvlan_subnet` / `vault_macvlan_gateway` | macvlan 网络所需的物理 LAN 子网/网关 |
| `vault_rt_main_1_ip` / `vault_rt_ap_1_ip` / `vault_pve_prod_1_ip` | Traefik 动态路由使用的基础设施 IP |

### 登录密码（可选——留空则自动生成并在 Phase 9 打印）

| 变量 | 留空行为 |
|---|---|
| `vault_gitlab_root_password` | GitLab 自动生成随机 root 密码 |
| `vault_netbox_superuser_password` | 首次启动自动生成随机 superuser 密码 |
| `vault_nextcloud_admin_password` | 首次启动自动生成随机管理员密码 |
| `vault_opencloud_admin_password` | 自动生成随机管理员密码（仅在首次 `opencloud init` 时生效） |
| `vault_obsidian_couchdb_password` | 首次启动自动生成随机 CouchDB 管理员密码 |
| `vault_ntfy_admin_password` | 首次启动自动生成随机管理员密码 |
| `vault_vaultwarden_admin_password` | 自动生成随机管理面板密码（其 Argon2 哈希派生成 `ADMIN_TOKEN`） |

Grafana（admin/admin + 强制改密）与 Authentik（bootstrap token 引导初始化流程）在首次 web 登录时配置，无需变量。

### 其它手动密钥

| 变量 | 用途 / 留空行为 |
|---|---|
| `vault_netbird_setup_key`（可选 `vault_netbird_management_url`） | NetBird 组网加入凭据（加入必需） |
| `vault_borgmatic_local_repo` / `vault_borgmatic_ssh_repo` / `vault_borgmatic_ssh_key_path` | 备份仓库目标；全部为空则跳过备份阶段 |

### 每主机（`inventory/host_vars/<hostname>/main.yml`）

用户维护的唯一 per-host 文件。所有托管主机的共享默认值位于 `inventory/group_vars/managed_nodes/`，并在此按主机覆盖（每节点设置在各节点重复，不再有 `group_vars/all/main.yml`）：

- `sys_timezone` —— 可选；group 默认值为 UTC（`inventory/group_vars/managed_nodes/main.yml`）。
- `sys_user` / `sys_puid` / `sys_pgid` —— 系统身份。
- `data_path` / `media_dir` / `downloads_dir` / `app_config_dir` —— 存储根：设置基路径与目录名；完整路径（`media_storage_root` 等）在 `hosts.yml` 的 `all.vars` 派生。
- `enable_security` / `enable_ssh_key_only` —— 安全加固开关，每主机用户管理。
- SSH 凭据 —— 显式公钥路径存放在 vault（`vault_hosts.<hostname>.ssh_pubkey_file`，由 `hosts.yml` 引用；私钥即同一路径去掉 `.pub`）。`ssh_password`（可选）为密码回退。
- `domain_name` / `admin_email` / `cloudflare_api_token` / `acme_email` —— 运行时 vault 别名。
- `<role>_<component>_enabled` —— 可选组件开关（默认关闭）。

### 控制节点前置条件

- Ansible core 处于支持范围（pin 在 `mise.toml`，当前 `>= 2.19, < 2.20`）+ Python 3：用 `mise install`（或 `make ans-deps-mise`）安装 pin 的工具链；apt/pip/pipx 等其它安装方式同样可用，playbook preflight 会校验引擎版本。再执行 `ansible-galaxy install -r requirements.yml`（或 `make ans-deps`）。
- `openssl`；vault 密码文件 `~/.config/projects/ansible-docker-stack-deployer/vault_pass`（vault 加密时必需，由 `make ans-vault-init` 幂等自动生成）。
- 每台主机一对密钥：控制节点上的公钥路径记录在 vault 的 `vault_hosts.<hostname>.ssh_pubkey_file`（私钥即同一路径去掉 `.pub`）。
- 目标机上的 `docker`（部署时也用于派生 Vaultwarden 的 Argon2id `ADMIN_TOKEN` 与 ntfy 的 bcrypt 管理哈希）。

---

## 2. 数据库与缓存拓扑

项目在 Phase 3 一次性创建**共享**的 Postgres 与 Valkey（`backend_net`，无出网），各应用或接入共享层，或自带存储。

| 组件 | 数据库 | 缓存/队列 | 类型 |
|---|---|---|---|
| Authentik | 共享 Postgres（`db_postgres`） | —（无 Redis） | 外部（共享） |
| NetBox | 共享 Postgres | 共享 Valkey（缓存 + RQ 队列） | 外部（共享） |
| n8n | 共享 Postgres | 共享 Valkey | 外部（共享） |
| Nextcloud | 共享 Postgres | 共享 Valkey（内存缓存 + 文件锁） | 外部（共享） |
| Seerr | 共享 Postgres | — | 外部（共享） |
| Vaultwarden | 共享 Postgres | — | 外部（共享） |
| Infisical | 共享 Postgres | **自带独立 Redis**（栈内） | 外部 DB + 自包含 Redis |
| GitLab | 自带 omnibus Postgres | — | 自包含 |
| OpenCloud | 内置 IDM（无共享 DB） | — | 自包含 |
| Obsidian（CouchDB） | 自带 CouchDB 数据存储 | — | 自包含 |
| ntfy | 自带 SQLite | — | 自包含 |
| Grafana | 内置 SQLite（`grafana-data` 卷） | — | 自包含 |
| Immich | 独立 vectorchord Postgres | — | 自包含（自带 Postgres） |
| Dispatcharr | 内置 Postgres | 内置 Redis（AIO 镜像） | 自包含 |
| qBittorrent、Sonarr、Radarr、Jellyfin 等 | — | — | 无数据库 |

共享凭据（`vault_generated.yml`）按主机自动下发；各应用的角色/数据库由 `db` 角色幂等创建。

---

## 3. 使用流程

### 第一步：准备控制节点

```bash
make ans-deps
make ans-vault-init   # 若缺失则生成 ~/.config/projects/ansible-docker-stack-deployer/vault_pass
```

为每台托管主机准备一对密钥：在每主机 vault 中把 `vault_hosts.<hostname>.ssh_pubkey_file` 设为该主机公钥在控制节点上的路径（私钥即同一路径去掉 `.pub`）。

从模板创建清单与每主机目录（真实的 `hosts.yml` 与每个 `host_vars/<hostname>/` 目录均被 gitignore）：

```bash
cp inventory/hosts.yml.example inventory/hosts.yml   # 然后修改主机名/IP
mkdir -p inventory/host_vars/<hostname>
cp inventory/host_vars/example/main.yml inventory/host_vars/<hostname>/main.yml
```

### 第二步：配置加密 vault

```bash
make ans-vault-new HOST=<hostname>   # 从示例创建该主机的加密 vault
make ans-vault-edit HOST=<hostname>  # 填写变量（vi）
```

按清单填写核心变量（也可直接用 `ansible-vault edit inventory/host_vars/<hostname>/vault.yml` 编辑）。登录密码变量可留空——部署时会自动生成并打印。

### 第三步：部署

```bash
# 完整基线（阶段 1–8）+ Phase 9 凭据汇总
make ans-site

# 聚焦运行单一组件（如仅部署 vaultwarden）
make ans-tags TAGS=vaultwarden
ansible-playbook site.yml --tags vaultwarden --limit <hostname>

# 触碰线上主机前先演练
make ans-check TAGS=<tag>
ansible-playbook site.yml --tags <tag> --check --diff
```

preflight play 校验运行中的 ansible-core 版本是否在支持范围内；随后所有被控主机均从控制机经 SSH 访问。

### Makefile 目标

`make` 封装了常用工作流，且所有部署/lint 目标都依赖 `ans-vault-init`，确保 vault 密码始终就位。完整列表见 `make help`：

| 目标 | 用途 |
|---|---|
| `ans-vault-init` / `new` / `edit` / `view` / `rekey` | 生成/迁移 vault 密码、创建/编辑/查看每主机 vault、轮换密码 |
| `ans-deps` | 从 `requirements.yml` 安装集合 |
| `ans-deps-mise` | 按 `mise.toml` 安装 pin 的控制节点工具链（`mise install`） |
| `ans-lint` | `--syntax-check site.yml` + `ansible-lint` |
| `ans-check` | 演练 `--check --diff`（可选 `TAGS=...`） |
| `ans-site` | 完整基线部署（阶段 1–9） |
| `ans-tags` | 聚焦部署：`make ans-tags TAGS=traefik,postgres` |
| `ans-system` … `ans-backup` | 按阶段部署（`--tags <phase>`） |
| `ans-creds` | 重新打印 Phase 9 自动生成的引导凭据 |
| `ans-flush` | 绕过 24 小时事实缓存（可选 `TAGS=...`） |
| `ans-vars` | 打印已解析的每主机变量（`HOST=<hostname>`，含解密后的 vault 值） |
| `ans-tags-list` | 列出 `roles` + `site.yml` 中所有组件 tag |
| `ans-ping` | 连通性检查 `managed_nodes` |
| `clean` | 删除 `.ansible_cache/` 与 `*.retry` |

### 第四步：执行结束后的配置（打印/待办）

运行结束后，**Phase 9 以可复制格式打印所有自动生成的凭据**。随后：

| 组件 | 首次登录动作 |
|---|---|
| **GitLab** | 以 `root` 登录（打印或自动生成的密码），并在 web UI 修改密码。 |
| **NetBox** | 以 `admin` 登录（打印的密码），并在 web UI 修改。 |
| **Nextcloud** | 以 `admin` 登录（打印的密码），并在 web UI 修改。 |
| **OpenCloud** | 以 `admin` 登录（打印的密码）；该密码仅在首次 init 时生效，之后请在 UI 修改。 |
| **Obsidian** | 在 Self-hosted LiveSync 插件中用 `admin` 与打印的密码（URI `https://obsidian.<domain>`）。 |
| **ntfy** | 以 `admin` 与打印的密码登录，然后为发送方签发访问令牌。 |
| **Vaultwarden** | 用打印的管理密码进入 `https://vault.<domain>/admin` → Invite User；首个注册账号成为 owner。 |
| **qBittorrent** | 用打印的 WebUI 密码登录，并在 web UI 修改。 |
| **Grafana** | 默认 `admin`/`admin`，首次登录强制改密。 |
| **Arcane** | 默认 `arcane`/`arcane-admin`，首次登录强制改密。 |
| **Authentik** | `akadmin` 密码经 bootstrap token 引导的初始化流程设置。 |
| **Infisical** | 在 web UI 注册首个管理员；未配置 SMTP 时，邮箱验证码出现在 `docker logs infisical`。 |
| **n8n** | 经 web UI 注册创建首个 owner 账号。 |

拓扑或变量变更后，用 `ansible-playbook ... --flush-cache` 刷新事实缓存（24 小时 jsonfile 缓存于 `.ansible_cache/`）。

---

## 版本与依赖更新

- 容器镜像 tag 固定在角色默认的 `*_version` 变量中，由 Renovate（Mend GitHub App，`renovate.json`）保持更新；每个变量上方有 `# renovate:` 注解。无状态/patch 更新自动合并，有状态/涉及迁移的组件需人工审核。
- `ansible-core`/`python`（`mise.toml`）与 `ansible-lint`（`ci/requirements.txt`）同样纳入跟踪，Galaxy collections（`requirements.yml`）亦然；工具链/CI 更新标记为 `review-required`。
- 版本由 release-please 依据 `main` 上的 Conventional Commits 自动发布，tag 形如 `vX.Y.Z`。

---

## 注意事项

- 托管主机仅支持 Debian。
- Docker 网络由 `docker` 角色（tag `network`）创建：`ingress_net`、`backend_net`（内部）、`egress_net`、`hms_net`、`macvlan_net`。
- SSH 加固默认值（关闭 host key 校验、pipelining、ControlPersist）是有意为之，请勿"修复"。
- 手动密钥的每主机覆盖写入 `host_vars/<hostname>/vault_*.yml`（创建后自动加载）。

---

## 许可证

本项目基于 MIT 协议发布，详见 `LICENSE`。
