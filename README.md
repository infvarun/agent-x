# Optimus — Enterprise Application Operations Copilot

Optimus (**Prime**) is a full-stack **React + Vite + Python FastAPI** copilot harness for enterprise application support and operations at Pfizer Digital.

Support teams (each with one or more **Leads** and **Members**) link their **Custom**, **SaaS**, or **COTS** applications from the ServiceNow CMDB, configure **Production / Staging** ServiceNow queues, Dynatrace observability entities, and Markdown operations runbooks, and collaborate with **Prime** to triage incidents, correlate telemetry, plan changes, and execute **human-approved** ServiceNow updates.

---

## Architecture

| Layer | Implementation |
| --- | --- |
| **Frontend** | React 19, Vite 8, Tailwind CSS v4, SWR (`client-swr-dedup`), lazy-loaded views/modals, SSE streaming |
| **Design System** | `DESIGN.md` — adapted from Miro's visual canvas system (`getdesign.md/miro/design-md`) using **Pfizer Blue (`#0000C9`)** in place of black |
| **Backend API** | FastAPI + SQLModel (`backend/app/`) |
| **Persistence** | PostgreSQL 16 via Docker Compose (`docker-compose.yml` + `psycopg[binary]`, configured in `backend/.env`); falls back to SQLite (`backend/optimus.db`) when `DATABASE_URL` is unset |
| **Authentication** | **PingFederate OAuth 2.0 (PKCE + RS256 JWKS)** emulated locally via Docker **Keycloak** (`optimus-pingfed-sso` on `:8180`, realm `pfizer-sso`), issuing Pfizer **Network ID (`ntid`)** and **Active Directory `CN=…` groups (`memberOf`)** with auto-provisioning & Team Lead/Member CN-group RBAC sync (`AUTH_MODE=hybrid` or strict `AUTH_MODE=oauth2`) |
| **Agent Harness & BYOK** | Copilot SDK–style BYOK provider registry (`backend/providers.json` + Settings UI) speaking OpenAI Chat Completions streaming + tool calling. Defaults to local **Ollama (`qwen3:8b`)**, with ready-to-enable profiles for **Pfizer MuleSoft AI Passthrough** (Gemini / Claude / OpenAI), **Google Gemini**, and **Azure OpenAI** |
| **ITSM & Observability** | Protocol interfaces (`ITSMConnector`, `ObservabilityConnector`) backed by a persistent SQLite mock store (`SERVICENOW_MODE=mock`, `DYNATRACE_MODE=mock`) with drop-in live connectors (`servicenow_rest.py`, `dynatrace_rest.py`) |
| **Safety & Governance** | Read, File, and Browser tools auto-execute inside per-conversation sandboxes; all ServiceNow write tools (`add_work_note`, `update_incident`, `create_incident`, `create_change_request`) and Python script execution (`run_python_script`) pause for explicit human **Approve & Execute / Reject** in the UI and write to `AuditLog` |

---

## 1. Quick Start

### Prerequisites
- **Node.js 22** & **pnpm 10** (`.mise.toml`)
- **Python 3.12+** & **uv**
- **Ollama** running locally with a tool-calling model (default: `qwen3:8b`)

### Start PostgreSQL, Connected Demo DBs & PingFederate SSO Emulator

```bash
# One-command setup: starts Docker Compose services, applies PostgreSQL schema/migrations,
# seeds Optimus (users, teams, CMDB apps, ITSM/Dynatrace, Global Skills, Agents, Vault),
# and seeds connected demo databases (MySQL, MSSQL, Oracle, Redis):
cp backend/.env.example backend/.env
./db/setup_all_dbs.sh
```

All standalone database DDL, incremental migrations, seed scripts, and manual CLI instructions are documented in [`db/README.md`](db/README.md):
- **PostgreSQL 16 (Primary):** `db/postgres/01_schema.sql`, `db/postgres/02_migrations.sql`, `db/postgres/03_seed_optimus.py`
- **Connected Demo DBs:** `db/demo/01_mysql_init.sql`, `db/demo/02_mssql_init.sql`, `db/demo/03_oracle_init.sql`, `db/demo/04_redis_seed.redis`, plus `docker/demo-dbs/seed_demo_dbs.py`

- **PostgreSQL 16** (`optimus-postgres`) on `127.0.0.1:5432` with persistent volume `optimus_pgdata`.
- **Keycloak PingFederate OAuth 2.0 Emulator** (`optimus-pingfed-sso`) on `http://localhost:8180` with auto-imported realm `pfizer-sso` (`docker/keycloak/pfizer-realm.json`).
  - Demo Pfizer Network IDs (password `pfizer123`): `DAVISR7` *(auto-provisions on first SSO login → Clinical Platforms Lead + Digital Patient Experience Member via AD CN groups)*, `CHENM12` *(DPE Lead)*, `KIMA04` *(DPE Member)*.
  - Swap the `OAUTH_*` / `OIDC_*` URLs in `backend/.env` to connect directly to enterprise Pfizer PingFederate.

### Run backend (FastAPI)

```bash
cd backend
uv sync
uv run uvicorn app.main:app --host 127.0.0.1 --port 8008 --reload
```

The database seeds automatically on startup. To wipe and reseed fresh demo timestamps:

```bash
cd backend
uv run python -m app.seed --reset
```

### Run frontend (React + Vite)

```bash
pnpm install
PORT=8443 pnpm dev
```

Open **http://localhost:8443**. Vite proxies `/api/*` to `http://127.0.0.1:8008` (override with `VITE_API_PROXY`).

### Tests & Build Checks

```bash
# Backend integration tests (auth, teams/RBAC, CMDB/apps, BYOK, approval-gated agent loop)
cd backend && uv run pytest -v

# Frontend type-check & production bundle
pnpm exec tsc --noEmit && pnpm build
```

---

## 2. BYOK Model Providers (Ollama, Pfizer Mule Passthrough, Gemini, Azure)

Providers are defined in `backend/providers.json` and can be updated live in the UI via **BYOK Providers** in the top bar (local overrides & keys are stored in gitignored `backend/providers.local.json`, or supplied via `backend/.env`).

- **Ollama (Local)** — Enabled by default at `http://localhost:11434/v1`. Auto-discovers installed local models via `/api/tags`.
- **Pfizer Mule AI Passthrough** — Pre-configured for OpenAI-compatible gateway routing (`gemini-2.5-pro`, `gemini-2.5-flash`, `claude-sonnet-4-5`, `gpt-4.1`) with `Authorization: Bearer` plus optional `client_id` / `client_secret` headers (`MULE_AI_BASE_URL`, `MULE_AI_API_KEY`, `MULE_CLIENT_ID`, `MULE_CLIENT_SECRET`).
- **Google Gemini (BYOK)** — Direct OpenAI-compatible Gemini endpoint (`GEMINI_API_KEY`).
- **Azure OpenAI (BYOK)** — Azure OpenAI v1 endpoint (`AZURE_OPENAI_BASE_URL`, `AZURE_OPENAI_API_KEY`).

Click **Test connection** on any provider card to verify endpoint reachability and latency.

---

## 3. Copilot Modes & Agent Tools

| Mode | Tools Enabled | Behavior |
| --- | --- | --- |
| **Ask** | Read-only tools | Fast, evidence-backed answers citing real ServiceNow records, Dynatrace signals, and runbooks |
| **Plan** | Read + File tools | Gathers live context, writes downloadable `plan.md` (and custom session files) to the **Files** tab |
| **Agent** | Read + File + Browser + Approval-Gated Write & Python tools | Generates downloadable files, drives a live Playwright Chrome browser with embedded screenshots in the **Browser** tab, and proposes ServiceNow writes or sandboxed Python scripts that pause for **Approve & Execute / Reject** |

### Tools Registered in the Harness (`backend/app/harness/tools.py`)
- **ServiceNow (Read):** `list_incidents`, `get_incident`, `list_changes`, `get_change`, `list_requests`, `search_cmdb`
- **Dynatrace (Read):** `list_dynatrace_problems`, `get_dynatrace_metrics`, `get_dynatrace_entity`
- **Knowledge & Ownership (Read):** `get_app_runbook` (includes custom App Skills), `get_team_directory`
- **Session File Generation (Plan & Agent — Auto-Run):** `write_session_file`, `read_session_file`, `list_session_files` (sandboxed per conversation with authenticated `/files/{id}/content` preview and `/files/{id}/download`)
- **Antigravity-Style Browser Use (Agent — Auto-Run via Playwright Chrome):** `browser_open`, `browser_click`, `browser_type`, `browser_screenshot`, `browser_extract`, `browser_close`
- **Computer Use & ServiceNow Writes (Agent — Human Approval Required):** `run_python_script` (runs in the conversation sandbox and auto-registers output files), `add_work_note`, `update_incident`, `create_incident`, `create_change_request`
- **Prime Config Copilot (`backend/app/harness/config_copilot.py`):** Embedded in App Configuration Canvas to add custom connections, App Skills, and custom Agent Tools dynamically

---

## 4. Switching to Live Enterprise Integrations

Copy `backend/.env.example` to `backend/.env` and configure any of the following:

- **PostgreSQL:** set `DATABASE_URL=postgresql+psycopg://...`
- **Microsoft Entra ID SSO:** set `AUTH_MODE=oidc`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL`
- **Live ServiceNow Table API:** set `SERVICENOW_MODE=rest`, `SERVICENOW_INSTANCE_URL`, `SERVICENOW_TOKEN` (or `SERVICENOW_USER` / `SERVICENOW_PASSWORD`)
- **Live Dynatrace API v2:** set `DYNATRACE_MODE=rest`, `DYNATRACE_ENV_URL`, `DYNATRACE_API_TOKEN`

---

## 5. Project Structure

```
├── DESIGN.md                           Miro-inspired Pfizer Blue design system spec
├── vite.config.ts                      React + Tailwind v4 + /api proxy to FastAPI
├── backend/
│   ├── pyproject.toml                  Python 3.12 + FastAPI + SQLModel + PyJWT + httpx
│   ├── providers.json                  BYOK provider templates (Ollama, Mule, Gemini, Azure)
│   ├── .env.example                    Environment variables reference
│   ├── tests/test_api.py               End-to-end pytest suite
│   └── app/
│       ├── main.py                     FastAPI app, CORS, lifespan seeding, /api/health
│       ├── config.py                   Pydantic settings (DB, Auth, BYOK, Connectors)
│       ├── db.py & models.py           SQLModel schema (Optimus + mock SN/DT tables)
│       ├── auth.py                     Dev JWT + Entra ID OIDC JWKS verifier + audit helper
│       ├── seed.py                     Seeded Pfizer teams, users, CMDB, incidents, problems
│       ├── harness/
│       │   ├── providers.py            BYOK ProviderRegistry + streaming OpenAI-compat client
│       │   ├── tools.py                Read/write tool specs, execution, UI artifact extraction
│       │   └── runtime.py              Multi-step SSE agent loop + approval pause/resume
│       ├── integrations/
│       │   ├── base.py & registry.py   ITSMConnector / ObservabilityConnector protocols
│       │   ├── servicenow_mock.py      SQLite-backed ServiceNow connector
│       │   ├── dynatrace_mock.py       SQLite problems + baseline-correlated metric series
│       │   ├── servicenow_rest.py      Live ServiceNow Table API connector
│       │   └── dynatrace_rest.py       Live Dynatrace Environment API v2 connector
│       └── routers/
│           ├── auth.py                 /api/auth/*
│           ├── teams.py                /api/teams/* (leads, members, RBAC)
│           ├── apps.py                 /api/cmdb/*, /api/apps/*, parallel /workspace snapshot
│           ├── providers.py            /api/providers/* (BYOK config + live test)
│           └── chat.py                 /api/conversations/*, /api/actions/*/decide, /api/audit
└── src/
    ├── App.tsx                         SWRConfig, auth shell, topbar, view routing
    ├── api.ts & types.ts               Typed REST + SSE streaming client & interfaces
    ├── index.css                       Pfizer Blue × Miro design tokens & component styles
    ├── components/
    │   ├── Icons.tsx, Modal.tsx        SVG icons, Prime mark, accessible <dialog>
    │   ├── Composer.tsx                BYOK model picker + Ask/Plan/Agent mode toggle
    │   ├── TelemetryChart.tsx          Memoized Dynatrace SVG time-series chart
    │   ├── MarkdownBody.tsx            Lazy-loaded GFM Markdown renderer
    │   ├── CopilotPanel.tsx            Streaming harness UI, tool traces, approval cards
    │   └── ProviderSettingsModal.tsx   Lazy-loaded BYOK config, Test Connection, Audit Log
    └── views/
        ├── LoginView.tsx               Dev engineer picker / Entra ID SSO token screen
        ├── HomeView.tsx                Operations command home + team/app cards
        ├── TeamSetupView.tsx           Create/join team + Lead/Member RBAC management
        ├── AppSetupView.tsx            ServiceNow CMDB catalog search & linking
        ├── AppConfigView.tsx           Lazy-loaded Miro dotted topology canvas + runbook editor
        └── WorkspaceView.tsx           Split operations board (Incidents/DT/CHG/RITM/Runbook)
```
