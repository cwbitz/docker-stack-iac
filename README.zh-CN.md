<div align="center">

# Ansible Docker Stack Deployer

[English](README.md) | [简体中文](README.zh-CN.md)

面向 Debian 主机、用 Docker Compose 部署整套应用栈的 Ansible 控制节点

一个控制节点、多台主机、无需重复配置

[![License](https://img.shields.io/badge/license-MIT-blue.svg?style=flat-square)](LICENSE)
</div>

---

## 项目简介

- **分层幂等部署**：先由 `ansible-playbook playbooks/bootstrap.yml` 在每台主机创建一次 `ansible` 服务账号，再由 `ansible-playbook playbooks/site.yml` 驱动各阶段——Docker 与网络、共享数据库、边缘基础设施、生产力、开发工具、媒体（HMS）、备份，以及最终的凭据汇总。
- **真实主机名清单**：主机以真实主机名寻址，但 `inventory/hosts.yml` 与每个真实的 `inventory/host_vars/<hostname>/` 目录均为本地文件（gitignore），仓库永不泄露网络拓扑。
- **仅从控制机执行**：playbook 始终在控制机驱动，所有被控主机经 SSH 访问——不存在本机执行模式。
- **支持的平台**：Debian 系 Linux（已测试），需预装 Docker Engine + Compose v2。时区探测等低成本环节尽量保持可移植，但非 Debian 主机为尽力而为，不作承诺。
- **凭据自助**：登录密码变量留空即生成一次并写回 `vault.yml`（用 `make print` 读取）；`make list` 列出已部署的 Web UI 地址与登录用户名。

---

## 1. 运行所需变量清单（Checklist）

所有变量位于 `inventory/host_vars/<hostname>/vault.yml`（加密；结构与说明见 `inventory/host_vars/example/vault.yml.example`）。真实主机名/IP 一律通过 `{{ vault_* }}` 引用。用户可配置的变量全部在 `host_vars/<hostname>/main.yml`（唯一 per-host 文件）；不再有 `group_vars/all`——SSH 连接选项内部逻辑位于 `group_vars/docker_hosts/main.yml`（无需用户维护）。单一 vault 存放：用户填写、控制端生成并下发给主机的值，以及被控机回传的值（API token）。

### 核心（必填）

| 变量 | 用途 |
|---|---|
| `vault_data_user` / `vault_data_puid` / `vault_data_pgid` | 共享数据身份（应用数据属主）与容器 PUID/PGID |
| `vault_host_ansible_user` / `vault_host_ansible_password` / `vault_host_ansible_ssh_pubkey_file` / `vault_host_ansible_ssh_privkey_file` | 稳态 `ansible` 账号；密钥优先，未配置密钥时才生成密码写入 `vault.yml`（私钥路径需显式指定） |
| `vault_host_admin_user` / `vault_host_admin_password` / `vault_host_admin_ssh_pubkey_file` / `vault_host_admin_ssh_privkey_file` | 排在 `ansible` 之后、`root` 之前探测的 bootstrap 身份；仅当 `host_admin_enabled` 开启时创建（始终设置密码） |
| `vault_host_root_password` / `vault_host_root_ssh_pubkey_file` / `vault_host_root_ssh_privkey_file` | 兜底 bootstrap 身份（用户名恒为 root） |
| `vault_acme_email` | ACME/Let's Encrypt 联系邮箱（证书到期通知；不验证） |
| `vault_app_admin_email` | 由应用自动创建的首个管理员邮箱（如 `admin@<域名>`） |
| `vault_cloudflare_api_token` | Cloudflare DNS-01 token，用于自动签发 TLS |
| `vault_traefik_dynamic_routers` | 非 Docker 核心基础设施的 Traefik 路由（列表；内部主机名 + 字面后端 URL） |

每主机非机密设置放在 `inventory/host_vars/<host>/main.yml`：`domain_name`（Traefik 基域名）、
`docker_network_macvlan_subnet` / `_gateway`（留空 = 不创建 macvlan 网络）、
`netbird_management_url`（留空 = NetBird Cloud）。

每台主机的管理地址**不是** vault 变量：它写在 gitignored 的 `inventory/hosts.yml` 中（`ansible_host`，committed 模板里是 `CHANGE_ME_HOST_IP` 占位符），由 `make host-init ... HOST_IP=<地址>` 写入。

### 登录密码（可选——留空则生成一次并写入 `vault.yml`）

| 变量 | 留空行为 |
|---|---|
| `vault_gitlab_root_password` | GitLab 自动生成随机 root 密码 |
| `vault_netbox_superuser_password` | 首次启动自动生成随机 superuser 密码 |
| `vault_nextcloud_admin_password` | 首次启动自动生成随机管理员密码 |
| `vault_opencloud_admin_password` | 自动生成随机管理员密码（仅在首次 `opencloud init` 时生效） |
| `vault_obsidian_couchdb_password` | 首次启动自动生成随机 CouchDB 管理员密码 |
| `vault_ntfy_admin_password` | 首次启动自动生成随机管理员密码 |
| `vault_vaultwarden_admin_password` | 自动生成随机管理面板密码（其 Argon2 哈希派生成 `ADMIN_TOKEN`） |
| `vault_authentik_admin_password` | 自动生成随机 `akadmin` 密码（仅在全新 Authentik 数据库首次启动时生效） |

Grafana（admin/admin + 强制改密）无需变量。Authentik 的 bootstrap token 仅用于 SSO 下发 API，不是登录凭据。

### 其它手动密钥

| 变量 | 用途 / 留空行为 |
|---|---|
| `vault_netbird_setup_key` | NetBird 组网加入凭据（加入必需） |
| `vault_borgmatic_local_repo` / `vault_borgmatic_ssh_repo` / `vault_borgmatic_ssh_privkey_file` | 备份仓库目标；全部为空则跳过备份阶段 |

### 每主机（`inventory/host_vars/<hostname>/main.yml`）

用户维护的唯一 per-host 文件。所有托管主机的共享默认值位于 `inventory/group_vars/docker_hosts/`，并在此按主机覆盖（每节点设置在各节点重复，不再有 `group_vars/all/main.yml`）：

- `timezone` —— 可选；留空（group 默认）时读取一次主机 IANA 时区。设置可覆盖容器 `TZ`（当与主机不同时作为逃生舱写回主机）。
- `data_user` / `data_puid` / `data_pgid` —— 共享数据身份。
- `data_path` / `media_dir` / `downloads_dir` / `app_config_dir` —— 存储根：设置基路径与目录名；完整路径（`media_storage_root` 等）在 `hosts.yml` 的 `all.vars` 派生。
- 连接身份 —— `host_ssh_identities.{ansible,admin,root}`（各含 `user`/`password`/`privkey`/`pubkey`，为 vault `vault_*` 的别名）。`make host-bootstrap` 按 `[ansible, admin, root]` 顺序探测；会创建/修复 `ansible`（除非已以其身份连接），并在配置后创建/授权 `admin`。`root` 始终存在。
- `hwaccel_enabled` / `hwaccel_backend` —— GPU 加速开关与主机后端（`auto|nvidia|amd|intel`）；多卡主机支持按组件覆盖。
- `domain_name` / `app_admin_email` / `acme_email` / `cloudflare_api_token` —— 运行时 vault 别名。
- `<role>_<component>_enabled` —— 可选组件开关（默认关闭）。

### 控制节点前置条件

- Ansible core 处于支持范围（pin 在 `.tool-versions`，当前 `>= 2.19, < 2.20`）+ Python 3：用 `make install` 安装 pin 的工具链与集合（或仅 `mise install` 安装工具链）；apt/pip/pipx 等其它安装方式同样可用，playbook preflight 会校验引擎版本。
- `openssl`；vault 密码文件 `~/.config/projects/docker-stack-iac/ansible_vault_password`（vault 加密时必需，由 `make vault-init` 幂等自动生成）。
- `sshpass` —— 仅在用密码凭据引导时需要（纯密钥引导不需要）；`make install` 会安装它（有免密 sudo 则用 apt，否则 rootless 装到 `~/.local/bin`），两条路径都失败即明确报错；bootstrap 中若仍缺失也会带提示快速失败。
- Keychain 3 —— 控制节点的 ssh-agent **兜底**（pinned zipapp），仅当私钥文件权限被 OpenSSH 拒绝时才需要（如 WSL `/mnt/c`，mode 0777）。`make install` 负责下载/校验/安装。部署/引导默认直接用私钥文件连接，仅在检测到此类权限问题时才自动启动 agent 并加载密钥。所有走 SSH 的目标都经由共享脚本 `scripts/run-with-ssh-agent.sh` 执行，并在私钥被拒时自动重试一次。
- 连接凭据：按 `[ansible, admin, root]` 顺序探测（密码或密钥）；`ansible` 密码未提供时自动生成，`admin` 仅在 `host_admin_enabled` 开启时创建。
- 目标机上的 `docker`（Engine + Compose v2 插件）——仅由 preflight 检测、绝不自动安装（部署时也用于派生 Vaultwarden 的 Argon2id `ADMIN_TOKEN` 与 ntfy 的 bcrypt 管理哈希）。

---

## 2. 数据库与缓存拓扑

项目在 Phase 3 一次性创建**共享**的 Postgres 与 Valkey（`backend_net`，无出网），各应用或接入共享层，或自带存储。

| 组件 | 数据库 | 缓存/队列 | 类型 |
|---|---|---|---|
| Authentik | 共享 Postgres（`postgres`） | —（无 Redis） | 外部（共享） |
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
| Grafana | 内置 SQLite（`grafana_data` 卷） | — | 自包含 |
| Immich | 独立 vectorchord Postgres | — | 自包含（自带 Postgres） |
| Dispatcharr | 内置 Postgres | 内置 Redis（AIO 镜像） | 自包含 |
| qBittorrent、Sonarr、Radarr、Jellyfin 等 | — | — | 无数据库 |

共享凭据（`vault.yml`）按主机自动下发；各应用的角色/数据库由 `db` 角色幂等创建。

---

## 3. 使用流程

### 第一步：准备控制节点

```bash
make install
make vault-init   # 若缺失则生成 ~/.config/projects/docker-stack-iac/ansible_vault_password
```

在每主机 vault 中登记连接身份（`host_ssh_identities`）：按 `[ansible, admin, root]` 顺序探测；`ansible` 账号密钥优先、未配置密钥时才生成密码；`admin` 仅在 `host_admin_enabled` 开启时创建；`root` 始终存在。

从模板创建清单与每主机目录（真实的 `hosts.yml` 与每个 `host_vars/<hostname>/` 目录均被 gitignore）：

```bash
cp inventory/hosts.yml.example inventory/hosts.yml   # 然后修改主机名/IP
mkdir -p inventory/host_vars/<hostname>
cp inventory/host_vars/example/main.yml inventory/host_vars/<hostname>/main.yml
```

### 第二步：配置加密 vault

```bash
make host-init HOST=<hostname> HOST_IP=<管理IP>   # 无注释生成 host_vars/<host> 并写入清单条目
                                            # （不传 IP 则写 CHANGE_ME_HOST_IP，preflight 会拒绝）
make vault-edit HOST=<hostname>  # 填写变量（vi）
```

按清单填写核心变量（也可直接用 `ansible-vault edit inventory/host_vars/<hostname>/vault.yml` 编辑）。登录密码变量可留空——部署时会自动生成并打印。preflight 会校验每台主机在 `inventory/hosts.yml` 里都有真实的 `ansible_host`：仍是 `CHANGE_ME_HOST_IP` 占位符时会**在建立任何连接之前**失败，并给出应执行的 `make host-init ... HOST_IP=` 命令。

### 第三步：部署

```bash
# 一键：先创建连接账号，再跑完整基线
make deploy

# 聚焦运行单一组件（如仅部署 vaultwarden）
make deploy TAGS=vaultwarden
ansible-playbook playbooks/site.yml --tags vaultwarden --limit <hostname>

# 仅 bootstrap（幂等；不需要跑 site 部署时单独执行）
make host-bootstrap

# 触碰线上主机前先演练
make dry-run TAGS=<tag>
ansible-playbook playbooks/site.yml --tags <tag> --check --diff
```

preflight play 校验运行中的 ansible-core 版本是否在支持范围内；随后所有被控主机均从控制机经 SSH 访问。

### Makefile 目标

`make` 封装了常用工作流，且所有部署目标都依赖 `vault-init`，确保 vault 密码始终就位。完整列表见 `make help`：

| 目标 | 用途 |
|---|---|
| `install` | 安装 pin 的工具链、集合与控制节点依赖（`sshpass`、Keychain 3）；任一依赖装不上即明确报错 |
| `vault-init` / `host-init` / `vault-edit` / `vault-view` | 生成 vault 密码、创建/编辑/查看每主机 vault |
| `dry-run` | 演练 `--check --diff`（可选 `TAGS=...`） |
| `host-bootstrap` | 仅 bootstrap：创建 `ansible`/`admin` 账号（`playbooks/bootstrap.yml`） |
| `deploy` | 先创建账号再完整基线部署；聚焦部署用 `TAGS=...`，如 `make deploy TAGS=traefik,postgres`；`FLUSH=1` 绕过缓存 |
| `list` | 列出已部署 Web UI 地址与登录用户名（读取运行中的 stack） |
| `print` | 打印已解析的每主机变量（`HOST=<hostname>`，含解密后的 vault 值） |
| `bench` | 对 hwaccel 容器的 GPU 路径做基准测试（可选、串行） |

`lint`（对全部 playbook 执行 `--syntax-check` + `ansible-lint`）是**内部**目标，由 CI
调用；它有意不在 `make help` 中展示，但开发者仍可直接执行。

已移除的便捷目标改用底层 Ansible 命令：连通性检查用 `ansible docker_hosts -m ping`，组件 tag 列表用 `ansible-playbook playbooks/site.yml --list-tags`，本地缓存/重试文件手动删除（`rm -rf .cache *.retry`）。

### 第四步：执行结束后的配置（输出/待办）

运行结束后，留空的用户可覆盖凭据会生成一次并写回 `vault.yml` 的同名变量（用 `make print HOST=<hostname>` 读取）；`make list` 列出所有已部署 Web UI 地址与登录用户名。原生首启凭据只有一个且不在 vault 中（GitLab 写 `/etc/gitlab/initial_root_password`）。登录后请修改：

| 组件 | 首次登录动作 |
|---|---|
| **GitLab** | 以 `root` + `vault.yml` 中的密码（或 `vault_gitlab_root_password`）登录，并在 web UI 修改密码。 |
| **NetBox** | 以 `admin` + `vault.yml` 中的密码登录，并在 web UI 修改。 |
| **Nextcloud** | 以 `admin` + `vault.yml` 中的密码登录，并在 web UI 修改。 |
| **OpenCloud** | 以 `admin` + `vault.yml` 中的密码登录；该密码仅在首次 init 时生效，之后请在 UI 修改。 |
| **Obsidian** | 在 Self-hosted LiveSync 插件中用 `admin` 与 `vault.yml` 中的密码（URI `https://obsidian.<domain>`）。 |
| **ntfy** | 以 `admin` + `vault.yml` 中的密码登录，然后为发送方签发访问令牌。 |
| **Vaultwarden** | 用 `vault.yml` 中的管理密码进入 `https://vault.<domain>/admin` → Invite User；首个注册账号成为 owner。 |
| **qBittorrent** | 以 `admin` + `vault.yml` 中的密码（`vault_qbittorrent_admin_password`）登录。 |
| **Grafana** | 默认 `admin`/`admin`，首次登录强制改密。 |
| **Arcane** | 默认 `arcane`/`arcane-admin`，首次登录强制改密。 |
| **Authentik** | 以 `akadmin` + `vault_authentik_admin_password`登录；bootstrap token 仅用于 SSO 下发 API。 |

**约定**：在任一应用 UI 中改密后，请把新值回填到对应的 `vault_*_password`。持久化的自动生成文件永不被覆盖，因此留空会一直报告原始（过期）值。
| **Infisical** | 在 web UI 注册首个管理员；未配置 SMTP 时，邮箱验证码出现在 `docker logs infisical`。 |
| **n8n** | 经 web UI 注册创建首个 owner 账号。 |

拓扑或变量变更后，用 `ansible-playbook ... --flush-cache` 刷新事实缓存（24 小时 jsonfile 缓存于 `.cache/facts/`）。

---

## 版本与依赖更新

- 容器镜像 tag 固定在角色默认的 `*_version` 变量中，由 Renovate（Mend GitHub App，`renovate.json`）保持更新；每个变量上方有 `# renovate:` 注解。无状态/patch 更新自动合并，有状态/涉及迁移的组件需人工审核。
- `ansible-core`/`python`/`ansible-lint`（`.tool-versions`；`ansible-lint` 经 mise 的 pipx 后端）同样纳入跟踪，Galaxy collections（`requirements.yml`）亦然；工具链/CI 更新标记为 `review-required`。
- 版本由 release-please 依据 `main` 上的 Conventional Commits 自动发布，tag 形如 `vX.Y.Z`。

---

## 注意事项

- 托管主机仅支持 Debian。
- Docker 网络由 `docker` 角色（tag `network`）创建：`ingress_net`、`backend_net`（内部）、`egress_net`、`hms_net`、`macvlan_net`。
- SSH 加固默认值（关闭 host key 校验、pipelining、ControlPersist）是有意为之，请勿"修复"。
- 手动密钥的每主机覆盖写入 `host_vars/<hostname>/vault_*.yml`（创建后自动加载）。
- 共享数据库容器名为 `postgres` 与 `valkey`（位于 `backend_net`）。从使用旧名 `db_postgres`/`db_valkey` 的版本升级时，首次部署后一次性清理遗留容器（`docker rm -f db_postgres db_valkey`）；由于卷以 `name:` 固定为 `postgres_data`/`valkey_data` 并被复用，数据不会丢失。

---

## 许可证

本项目基于 MIT 协议发布，详见 `LICENSE`。
