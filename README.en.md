# URnetwork Residential Proxy Reroller

[简体中文](README.md) | English

[![CI](https://github.com/giovannizhu/urnetwork-reroll/actions/workflows/ci.yml/badge.svg)](https://github.com/giovannizhu/urnetwork-reroll/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Live Demo](https://img.shields.io/badge/Live%20Instance-reroll.mindstream.site-16a34a)](https://reroll.mindstream.site/)

A bilingual (`zh`/`en`) web app, shared Python core engine, and CLI for inspecting a URnetwork free-plan **Proxy** and running a bounded **Hunt** until its **Exit** qualifies as **Residential** with **Single-Exit Lock** enabled.

> **Live Community Instance:** Try it immediately at **[https://reroll.mindstream.site/](https://reroll.mindstream.site/)** with zero setup. The hosted instance runs strictly in RAM with automatic upstream session revocation on disconnect, tab close, or 15 minutes of inactivity. For dedicated quotas or full control, self-host with Docker Compose or run the CLI locally below.
>
> **Unofficial Community Tool:** This project is an independent open-source community tool and is not affiliated with, sponsored by, or endorsed by URnetwork. Use at your own discretion and in accordance with URnetwork's Terms of Service.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/workbench-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/workbench-light.png">
  <img alt="URnetwork Residential Proxy Reroller Workbench" src="docs/images/workbench-light.png" width="100%">
</picture>

---

## Features

- **Ephemeral RAM-Only Sessions** — Paste a short-lived, single-use **Auth Code** (`授权码`) from URnetwork's homepage. The redeemed **Session** stays strictly in server RAM, is never written to disk, databases, or logs, and is revoked upstream on disconnect, tab close, idle timeout, or optional immediate revoke-on-success.
- **Free-Plan Safety Guards** — Inspect an existing **Proxy** non-destructively (**Check Current Proxy**) for **Exit Drift**, require explicit confirmation before replacing a single existing **Proxy**, and automatically block destructive operations when multiple active **Proxies** are detected (URnetwork Pro multi-Proxy subscriptions are unsupported).
- **Multi-Stage Screening Pipeline & Diagnostic Badges** — Verifies **Single-Exit Lock** across 5 independent IP echo probes, filters via `IPPure` and `proxycheck.io` (with graceful degradation on rate limits), and surfaces transparent diagnostic badges (`IPPure` `fraudScore`, `proxycheck.io` `devices`, `Scamalytics`, and `RDAP` `port43`).
- **Live SSE Hunt Timeline** — Streams **Roll** results in real time over Server-Sent Events with a live countdown during URnetwork's 5-creates-per-minute rate limit, 15-second keepalive heartbeats, and instant cancellation.
- **Preferred HTTPS Proxy Output** — Presents the SNI-authenticated `https_proxy_url` for one-click copy, alongside a collapsible legacy `http://` Basic URL and `curl` verification command.
- **Single-Container Packaging + Shared CLI** — Multi-stage Docker image bundling the compiled React UI, FastAPI backend, and `urnetwork-reroll` CLI over the same Python core engine.

---

## Quick Start

### Option 1: Hosted Community Instance (Fastest)

1. Open **[https://reroll.mindstream.site/](https://reroll.mindstream.site/)**.
2. Copy a fresh single-use **Auth Code** from URnetwork's homepage and connect.
3. Run **Check Current Proxy** non-destructively or start a country-targeted **Hunt**.
4. Copy the winning `HTTPS Proxy URL`. Optionally check **Revoke Session immediately on success**, or click **Disconnect & Revoke Session** when done.

> The community instance enforces per-IP concurrency limits (1 active Hunt per IP, up to 30 Rolls) on a read-only container filesystem. For scripted or high-volume use, self-host via Docker Compose or use the CLI below.

### Option 2: Docker Compose (Recommended Self-Hosting)

1. Clone the repository and create your environment file:

   ```bash
   git clone https://github.com/giovannizhu/urnetwork-reroll.git
   cd urnetwork-reroll
   cp .env.example .env
   ```

2. Review `.env` (defaults bind safely to `127.0.0.1:8000` with `TRUST_CF_CONNECTING_IP=false`).

3. Pull the pre-built image and start the container (append `--build` to compile locally from source):

   ```bash
   docker compose up -d
   ```

4. Open `http://127.0.0.1:8000` in your browser, paste a fresh **Auth Code** (`授权码`) from URnetwork's homepage, and connect.

Check health at any time:

```bash
curl -s http://127.0.0.1:8000/api/health
```

### Option 3: CLI (Local or via Docker)

Install locally with [`uv`](https://docs.astral.sh/uv/):

```bash
uv sync
```

Inspect your current **Proxy** non-destructively (prompts for an **Auth Code** if omitted, and always revokes the redeemed **Session** upstream on exit):

```bash
uv run urnetwork-reroll --check-only
```

Run a **Hunt** targeting the United States (up to 15 **Rolls**) with structured JSON output:

```bash
uv run urnetwork-reroll --auth-code "<YOUR_AUTH_CODE>" --country US --max-tries 15 --yes --json
```

Run the CLI directly from the pre-built Docker image without installing Python locally:

```bash
docker run --rm -it ghcr.io/giovannizhu/urnetwork-reroll:latest urnetwork-reroll --check-only
```

CLI authentication options:
- `--auth-code <CODE>` or `URNETWORK_AUTH_CODE` env var (or interactive hidden prompt): redeems a fresh **Session** and **always revokes it upstream** on exit, exhaustion, error, or `Ctrl+C`.
- `URNETWORK_TOKEN` env var: uses an existing URnetwork credential directly for local scripted use (not revoked on exit).

---

## Operator Configuration

All web-service settings are configured via environment variables (see [`.env.example`](.env.example)):

| Variable | Default | Description |
| --- | --- | --- |
| `HOST_BIND` | `127.0.0.1` | Host interface bound by `docker-compose.yml` (`127.0.0.1` recommended behind a reverse proxy). |
| `PORT` | `8000` | Host port exposed by `docker-compose.yml`. |
| `MAX_CONCURRENT_HUNTS_PER_IP` | `1` | Maximum concurrent active **Hunts** per visitor IP (`HTTP 429` on excess). |
| `MAX_CONCURRENT_HUNTS_GLOBAL` | `10` | Maximum concurrent active **Hunts** across the entire instance (`HTTP 429` on excess). |
| `MAX_ROLLS_DEFAULT` | `15` | Default **Roll** limit pre-filled in the web UI (clamped to `MAX_ROLLS_HARD_LIMIT`). |
| `MAX_ROLLS_HARD_LIMIT` | `30` | Server-enforced ceiling on **Rolls** per **Hunt** (exposed to the UI via `/api/config`). |
| `SESSION_IDLE_TIMEOUT_SECONDS` | `900` | Inactivity timeout (default 15 minutes) before a RAM **Session** is automatically revoked upstream. |
| `TRUST_CF_CONNECTING_IP` | `false` | When `true`, per-IP concurrency limits read `CF-Connecting-IP`. Keep `false` unless all traffic is strictly routed through Cloudflare. |
| `PROXYCHECK_API_KEY` | *(unset)* | Optional `proxycheck.io` key to raise the daily quota above the keyless 100/day tier. Never logged or exposed to browsers. |
| `COOKIE_SECURE` | *(auto)* | Optional override (`true`/`false`) for the `HttpOnly` **Session** cookie `Secure` flag. Leave unset to auto-detect from HTTPS / `X-Forwarded-Proto: https`. |

---

## Deploying Behind Cloudflare Proxy

This service is designed to run as a Dockerized Python backend behind Cloudflare proxy (see [ADR-0001](docs/adr/0001-docker-backend-over-cloudflare-workers.md)):

1. **Client IP Isolation (`TRUST_CF_CONNECTING_IP`):**
   - Set `TRUST_CF_CONNECTING_IP=true` **only** when your origin firewall / Cloudflare Tunnel blocks direct non-Cloudflare access. Otherwise an attacker could spoof `CF-Connecting-IP` to bypass per-IP concurrency caps.
2. **SSE Streaming & 100-Second Read Timeout:**
   - `POST /api/hunts` responds with `Content-Type: text/event-stream`, `Cache-Control: no-cache`, and `X-Accel-Buffering: no`.
   - The server emits `: keepalive` SSE comments every **15 seconds**, keeping long **Hunts** and 65-second URnetwork rate-limit pauses well under Cloudflare's 100-second idle read timeout.
   - If using Nginx in front of the container, ensure `proxy_buffering off;` and `proxy_http_version 1.1;` are set on `/api/hunts`.
3. **Cookies over HTTPS:**
   - Ensure your reverse proxy forwards `X-Forwarded-Proto: https` (or set `COOKIE_SECURE=true`) so the `HttpOnly; SameSite=Lax` **Session** cookie receives the `Secure` attribute.

---

## Security & Zero-Persistence Model

Per [ADR-0002](docs/adr/0002-ephemeral-in-memory-sessions.md):

- **RAM-Only Credentials:** Redeemed URnetwork `by_jwt` credentials are stored exclusively in an in-memory server registry and mapped to an opaque `HttpOnly` browser cookie. Credentials are never sent to the browser, persisted to disk or a database, or written to logs.
- **Read-Only Container Filesystem:** `docker-compose.yml` mounts the container root filesystem read-only (`read_only: true`, non-root `appuser`, `no-new-privileges:true`), enforcing zero disk persistence at the container boundary.
- **Automatic Upstream Revocation:** Every **Session** is revoked via URnetwork's `POST /network/revoke-session` on:
  - Explicit **Disconnect & Revoke Session** click,
  - Tab/window close (`pagehide` beacon with a short reload grace window),
  - Server idle timeout (`SESSION_IDLE_TIMEOUT_SECONDS`, default 15 minutes),
  - Optional **Revoke Session immediately on success** toggle (the winning **Proxy** URL is delivered to the browser first before revoking), or
  - Container shutdown.

---

## Screening Pipeline Overview

Each **Roll** creates a URnetwork **Proxy** with **Single-Exit Lock** (`window_size` locked to `1`) and runs the pluggable screening pipeline:

1. **Single-Exit Lock** — Probes 5 independent IP echo endpoints through the **Proxy** concurrently; passes only if at least 3 succeed and all report the exact same **Exit** IP (otherwise flags **Exit Drift**).
2. **`IPPure`** — Checks `https://my.ippure.com/v1/info` through the **Proxy**; requires `isResidential == true`, `isBroadcast == false`, and matching target country. Captures `fraudScore` as a diagnostic badge.
3. **`proxycheck.io`** — Queries directly (not through the **Proxy**) for VPN/hosting/risk checks; requires `proxy != "yes"`, `risk <= 33`, and `Residential`, `Wireless`, or allowlisted home-ISP `Business`. Degrades gracefully on rate limits or transient outages without falsely rejecting an `IPPure`-passing **Residential** **Exit**.
4. **`Scamalytics` & `RDAP`** — Direct diagnostic-only enrichers capturing `Scamalytics` risk/score and `RDAP` native RIR (`port43`, following redirects across ARIN/RIPE/APNIC/LACNIC) without causing false hard-failures.

During a **Hunt**, `proxycheck.io`, `Scamalytics`, and `RDAP` run only after `IPPure` passes to conserve keyless daily quotas. During **Check Current Proxy** (`--check-only`), all stages run even on non-**Residential** or drifted **Exits** to aid troubleshooting.

---

## Development & Verification

Prerequisites: Python 3.12+, [`uv`](https://docs.astral.sh/uv/), Node 24+, and Docker.

```bash
# 1. Install Python dependencies (including dev + Playwright E2E)
uv sync --dev

# 2. Run fast unit & high-seam integration tests
uv run pytest -v

# 3. Lint Python source and tests
uv run ruff check src tests

# 4. Type-check and build the React frontend bundle
cd frontend && npm ci && npm run lint && npm run build && cd ..

# 5. Run full-stack Playwright browser E2E tests (real built UI + FastAPI over test seams)
#    First time on a fresh machine: uv run playwright install chromium
uv run pytest -m e2e -v
```

For local hot-reload development:

```bash
# Terminal 1: FastAPI backend
uv run uvicorn urnetwork_reroll.web.app:app --reload --port 8000

# Terminal 2: Vite frontend dev server (proxies /api -> 127.0.0.1:8000)
cd frontend && npm run dev
```

---

## Disclaimer & License

- This is an **unofficial community tool** not affiliated with or endorsed by URnetwork.
- Automated **Proxy** replacement is subject to URnetwork's platform rules and rate limits (5 creations per minute on free plans). You are solely responsible for ensuring your use complies with URnetwork's Terms of Service.
- Contributions are welcome — see [CONTRIBUTING.md](CONTRIBUTING.md).
- Released under the [MIT License](LICENSE).
