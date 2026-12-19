# URnetwork 家宽代理抽卡工具

简体中文 | [English](README.en.md)

[![CI](https://github.com/giovannizhu/urnetwork-reroll/actions/workflows/ci.yml/badge.svg)](https://github.com/giovannizhu/urnetwork-reroll/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![在线使用](https://img.shields.io/badge/在线体验-reroll.mindstream.site-16a34a)](https://reroll.mindstream.site/)

面向 URnetwork 免费套餐的双语（`zh`/`en`）Web 应用、共享 Python 核心引擎与命令行工具：非破坏性检测当前**代理**的**出口**质量，或在限定次数内发起**抽卡任务**，直至命中开启**单出口锁定**的**家宽**出口。

> **在线体验（社区实例）：** 可直接访问 **[https://reroll.mindstream.site/](https://reroll.mindstream.site/)** 开箱即用，无需本地部署。实例遵循纯内存零持久化原则，退出或闲置 15 分钟自动撤销上游会话；若需独享配额或完全掌控运行环境，也支持下方一键 Docker 自托管或 CLI 运行。
>
> **非官方社区工具：** 本项目为独立开源社区工具，与 URnetwork 官方无任何隶属、赞助或背书关系。请自行评估并在遵守 URnetwork 服务条款（ToS）的前提下使用。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-zh-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-zh-light.png">
  <img alt="URnetwork 家宽代理抽卡工具界面" src="docs/images/workbench-zh-light.png" width="100%">
</picture>

---

## 核心特性

- **纯内存临时会话（零持久化）** — 粘贴从 URnetwork 主页获取的一次性短期**授权码**。兑换后的**会话**凭证仅保存在服务端内存中，绝不写入磁盘、数据库或日志，并在手动断开、关闭标签页、闲置超时或可选的“抽卡成功后立即撤销会话”时自动向上游撤销。
- **免费套餐安全防护** — 支持无损**检测当前代理**以排查**出口漂移**；替换单个已有**代理**前强制二次确认；当检测到账号存在多个活跃**代理**（如 URnetwork Pro 套餐）时自动拦截破坏性操作。
- **多阶段筛选流水线与透明诊断** — 通过 5 个独立 IP 回显探针验证**单出口锁定**，结合 `IPPure` 与 `proxycheck.io`（限流时自动优雅降级）完成**家宽**判定，并展示完整诊断信息（`IPPure` `fraudScore`、`proxycheck.io` `devices`、`Scamalytics` 风险分以及 `RDAP` 原生 `port43`）。
- **实时 SSE 抽卡进度** — 基于 Server-Sent Events 实时推送每次**单次抽卡**阶段与结果，内置 URnetwork 5 次/分钟限流倒计时、15 秒保活心跳以及随时中断能力。
- **优先输出 HTTPS 代理地址** — 默认展示支持一键复制的 SNI 认证 `https_proxy_url`，同时提供可折叠的兼容 `http://` Basic 地址与 `curl` 验证命令。
- **单容器部署 + 共享引擎 CLI** — 多阶段构建的单一 Docker 镜像同时打包编译后的 React 前端、FastAPI 后端与 `urnetwork-reroll` 命令行工具，前后端与 CLI 共用同一套核心引擎。

---

## 快速开始

### 方式一：直接使用社区在线实例（最快捷）

1. 访问 **[https://reroll.mindstream.site/](https://reroll.mindstream.site/)**。
2. 在 URnetwork 主页生成并复制一次性**授权码**，粘贴到页面中点击连接。
3. 可先点击**检测当前代理**查看现状，或选择目标国家发起**抽卡任务**。
4. 命中**家宽**出口后一键复制 `HTTPS 代理地址`；建议勾选**抽卡成功后立即撤销会话**，或在完成后手动点击**断开并撤销会话**。

> 社区实例启用了单 IP 并发限制（1 个活跃任务/IP，单次上限 30 抽）与只读容器文件系统。如需高频脚本化使用，请使用下方自托管或 CLI 方式。

### 方式二：Docker Compose（推荐自托管）

1. 克隆仓库并准备环境变量文件：

   ```bash
   git clone https://github.com/giovannizhu/urnetwork-reroll.git
   cd urnetwork-reroll
   cp .env.example .env
   ```

2. 检查 `.env` 配置（默认安全绑定在 `127.0.0.1:8000`，且 `TRUST_CF_CONNECTING_IP=false`）。

3. 拉取预构建镜像并启动容器（如需从源码本地编译，追加 `--build`）：

   ```bash
   docker compose up -d
   ```

4. 在浏览器打开 `http://127.0.0.1:8000`，粘贴从 URnetwork 主页复制的新鲜**授权码**即可连接。

随时检查服务健康状态：

```bash
curl -s http://127.0.0.1:8000/api/health
```

### 方式三：命令行工具 CLI（本地或容器内运行）

使用 [`uv`](https://docs.astral.sh/uv/) 本地安装：

```bash
uv sync
```

非破坏性检测当前**代理**（省略参数时会交互式隐藏输入**授权码**，退出时自动向上游撤销本次**会话**）：

```bash
uv run urnetwork-reroll --check-only
```

向美国发起一次最多 15 次**单次抽卡**的**抽卡任务**并输出结构化 JSON：

```bash
uv run urnetwork-reroll --auth-code "<YOUR_AUTH_CODE>" --country US --max-tries 15 --yes --json
```

也可以直接通过预构建的 Docker 镜像运行 CLI，无需本机安装 Python：

```bash
docker run --rm -it ghcr.io/giovannizhu/urnetwork-reroll:latest urnetwork-reroll --check-only
```

CLI 认证方式说明：
- `--auth-code <CODE>` 或环境变量 `URNETWORK_AUTH_CODE`（或交互式输入）：兑换新的临时**会话**，且无论正常结束、次数耗尽、出错还是 `Ctrl+C`，**退出时一律自动向上游撤销**。
- 环境变量 `URNETWORK_TOKEN`：本地脚本复用已有 URnetwork 凭证（退出时不会自动撤销）。

---

## 运维配置项

所有 Web 服务参数均通过环境变量配置（参见 [`.env.example`](.env.example)）：

| 变量名 | 默认值 | 说明 |
| --- | --- | --- |
| `HOST_BIND` | `127.0.0.1` | `docker-compose.yml` 绑定的宿主机地址（建议反代前置时保持 `127.0.0.1`）。 |
| `PORT` | `8000` | `docker-compose.yml` 暴露的宿主机端口。 |
| `MAX_CONCURRENT_HUNTS_PER_IP` | `1` | 单个访客 IP 允许的最大并发**抽卡任务**数（超限返回 `HTTP 429`）。 |
| `MAX_CONCURRENT_HUNTS_GLOBAL` | `10` | 全实例允许的最大全局并发**抽卡任务**数（超限返回 `HTTP 429`）。 |
| `MAX_ROLLS_DEFAULT` | `15` | Web 界面默认预填的最大**单次抽卡**次数（受 `MAX_ROLLS_HARD_LIMIT` 约束）。 |
| `MAX_ROLLS_HARD_LIMIT` | `30` | 服务端强制执行的单次任务**单次抽卡**硬上限（通过 `/api/config` 下发前端）。 |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `900` | 内存**会话**闲置超时秒数（默认 15 分钟），超时后自动向上游撤销。 |
| `TRUST_CF_CONNECTING_IP` | `false` | 设为 `true` 时，按 IP 并发限制会读取 `CF-Connecting-IP`。仅在所有流量严格经由 Cloudflare 转发时开启。 |
| `PROXYCHECK_API_KEY` | *(未设置)* | 可选的 `proxycheck.io` API Key，用于提升每日免费 100 次查询配额。绝不记录日志或暴露给前端。 |
| `COOKIE_SECURE` | *(自动)* | 可选覆写（`true`/`false`）`HttpOnly` **会话** Cookie 的 `Secure` 标记。留空时根据 HTTPS / `X-Forwarded-Proto: https` 自动判断。 |

---

## 部署在 Cloudflare 代理之后

本服务默认架构为 Cloudflare 代理后端的 Docker 化 Python 服务（详见 [ADR-0001](docs/adr/0001-docker-backend-over-cloudflare-workers.md)）：

1. **客户端 IP 隔离（`TRUST_CF_CONNECTING_IP`）：**
   - 仅当源站防火墙或 Cloudflare Tunnel 阻断了所有非 Cloudflare 直连流量时，再将 `TRUST_CF_CONNECTING_IP` 设为 `true`，以防伪造请求头绕过单 IP 并发限制。
2. **SSE 流式传输与 100 秒空闲超时：**
   - `POST /api/hunts` 返回 `Content-Type: text/event-stream`、`Cache-Control: no-cache` 与 `X-Accel-Buffering: no`。
   - 服务端每 **15 秒**发送一次 `: keepalive` 心跳注释，确保长耗时**抽卡任务**及 65 秒限流等待远低于 Cloudflare 的 100 秒空闲读超时。
   - 若前端使用 Nginx 反向代理，请为 `/api/hunts` 配置 `proxy_buffering off;` 与 `proxy_http_version 1.1;`。
3. **HTTPS Cookie 安全属性：**
   - 请确保反向代理转发 `X-Forwarded-Proto: https`（或显式设置 `COOKIE_SECURE=true`），使 `HttpOnly; SameSite=Lax` **会话** Cookie 正确携带 `Secure` 属性。

---

## 安全与零持久化模型

依据 [ADR-0002](docs/adr/0002-ephemeral-in-memory-sessions.md)：

- **纯内存凭证：** 兑换后的 URnetwork `by_jwt` 凭证仅驻留在服务端内存注册表中，通过不透明的 `HttpOnly` Cookie 与浏览器绑定，绝不下发至浏览器、不落盘、不入库、不打日志。
- **只读容器文件系统：** `docker-compose.yml` 以只读根文件系统（`read_only: true`、非 root `appuser`、`no-new-privileges:true`）运行容器，从容器边界强约束零落盘。
- **自动上游撤销：** 任何**会话**在以下任一时机均会自动调用 URnetwork `POST /network/revoke-session` 撤销：
  - 点击**断开并撤销会话**；
  - 关闭浏览器标签页/窗口（带短暂刷新宽限期的 `pagehide` beacon）；
  - 达到服务端闲置超时（`SESSION_IDLE_TIMEOUT_SECONDS`，默认 15 分钟）；
  - 开启**抽卡成功后立即撤销会话**（先将命中的**代理**地址交付浏览器，再撤销上游会话）；
  - 容器停止或重启时。

---

## 筛选流水线说明

每次**单次抽卡**都会启用**单出口锁定**（`window_size` 锁定为 `1`）创建 URnetwork **代理**，并依次执行可插拔检测流水线：

1. **单出口锁定验证** — 通过该**代理**并发探测 5 个独立 IP 回显服务；至少 3 个成功且返回完全一致的**出口** IP 才通过，否则标记**出口漂移**。
2. **`IPPure`** — 通过**代理**查询 `https://my.ippure.com/v1/info`，要求 `isResidential == true`、`isBroadcast == false` 且国家代码与目标一致，同时记录 `fraudScore` 供诊断展示。
3. **`proxycheck.io`** — 直连查询（不经**代理**）检测 VPN/机房与风险分；要求 `proxy != "yes"`、`risk <= 33` 且类型为 `Residential`、`Wireless` 或白名单家宽运营商的 `Business`。遇到限流或短暂故障时优雅降级，不误杀已通过 `IPPure` 的**家宽**出口。
4. **`Scamalytics` 与 `RDAP`** — 直连补充诊断信息，抓取 `Scamalytics` 风险分与 `RDAP` 原生 RIR（`port43`，自动跟随 ARIN/RIPE/APNIC/LACNIC 重定向），仅作诊断展示不引起误杀。

在**抽卡任务**中，仅当 `IPPure` 通过后才执行 `proxycheck.io`、`Scamalytics` 与 `RDAP`，以节省每日免费配额；而在**检测当前代理**（`--check-only`）模式下，即便当前**出口**是非家宽或发生漂移，也会跑完全部阶段便于排查。

---

## 本地开发与验证

环境要求：Python 3.12+、[`uv`](https://docs.astral.sh/uv/)、Node.js 24+ 与 Docker。

```bash
# 1. 安装 Python 依赖（含开发工具与 Playwright）
uv sync --dev

# 2. 运行单元测试与集成测试
uv run pytest -v

# 3. 检查 Python 代码风格
uv run ruff check src tests

# 4. 前端代码检查、类型校验与构建
cd frontend && npm ci && npm run lint && npm run build && cd ..

# 5. 运行全栈 Playwright 浏览器端到端测试（真实前端包 + FastAPI 测试桩）
#    首次运行需安装浏览器：uv run playwright install chromium
uv run pytest -m e2e -v
```

本地热重载开发：

```bash
# 终端 1：FastAPI 后端
uv run uvicorn urnetwork_reroll.web.app:app --reload --port 8000

# 终端 2：Vite 前端开发服务器（自动将 /api 代理至 127.0.0.1:8000）
cd frontend && npm run dev
```

---

## 免责声明与开源协议

- 本项目为**非官方社区工具**，与 URnetwork 官方无任何关联或背书。
- 自动化替换**代理**受 URnetwork 平台规则与频率限制（免费套餐每分钟最多创建 5 次）约束，请确保您的使用符合 URnetwork 服务条款。
- 欢迎参与贡献，请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 基于 [MIT License](LICENSE) 协议开源。
