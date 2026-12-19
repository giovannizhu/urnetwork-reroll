# Contributing

Thank you for your interest in contributing to **URnetwork Residential Proxy Reroller**.

## Repository Layout

| Path | Description |
| --- | --- |
| `src/urnetwork_reroll/core/` | Shared Python core engine: URnetwork API client, pluggable screening pipeline (`Single-Exit Lock`, `IPPure`, `proxycheck.io`, `Scamalytics`, `RDAP`), and bounded Hunt orchestrator. |
| `src/urnetwork_reroll/web/` | FastAPI web service, ephemeral RAM-only Session registry, SSE Hunt streaming, and operator concurrency guards. |
| `src/urnetwork_reroll/cli/` | Command-line interface (`urnetwork-reroll`) built over the same core engine. |
| `frontend/` | Bilingual (`zh`/`en`) React + TypeScript + Vite + Tailwind CSS / shadcn UI SPA. |
| `tests/` | Unit tests (`tests/unit/`), high-seam API/CLI integration tests (`tests/integration/`), deterministic fakes (`tests/fakes/`), and full-stack Playwright E2E tests (`tests/e2e/`). |
| `docs/adr/` | Architecture Decision Records capturing key design choices. |
| `GLOSSARY.md` | Canonical domain vocabulary used across code, UI copy, tests, and documentation. |

Before proposing changes, read [`GLOSSARY.md`](GLOSSARY.md) and [`docs/adr/`](docs/adr/) so terminology and architectural boundaries stay consistent.

## Local Development

Prerequisites: Python 3.12+, [`uv`](https://docs.astral.sh/uv/), and Node.js 24+.

```bash
# Install Python dependencies (including dev tools & Playwright)
uv sync --dev

# Install frontend dependencies
cd frontend && npm ci && cd ..
```

Run the backend and frontend with hot reload in two terminals:

```bash
# Terminal 1: FastAPI backend
uv run uvicorn urnetwork_reroll.web.app:app --reload --port 8000

# Terminal 2: Vite dev server (proxies /api -> 127.0.0.1:8000)
cd frontend && npm run dev
```

## Verification Checks

All pull requests must pass the same checks enforced in CI:

```bash
# 1. Python lint
uv run ruff check src tests

# 2. Fast unit & integration tests
uv run pytest -v

# 3. Frontend lint, type-check, and production bundle
cd frontend && npm run lint && npm run build && cd ..

# 4. Full-stack Playwright browser E2E tests (runs against built UI + FastAPI test seams)
# First time on a fresh machine: uv run playwright install chromium
uv run pytest -m e2e -v
```

## Security & Privacy Rules

- **Never commit credentials or secrets**: keep `.env`, `.token`, real URnetwork Auth Codes, JWTs, or personal proxy URLs out of code, tests, fixtures, and screenshots.
- **Preserve the zero-persistence boundary** ([ADR-0002](docs/adr/0002-ephemeral-in-memory-sessions.md)): redeemed URnetwork Sessions must remain strictly in server RAM and must never be written to disk, databases, or logs.
- **Use deterministic fakes in tests**: unit, integration, and E2E tests run offline against `tests/fakes/` without touching live URnetwork or third-party screening endpoints.
