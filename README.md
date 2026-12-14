# Telecom AI NOC Copilot: Alarm Management MVP

[![CI](https://github.com/nikhil2sharma/Telecom-AI-NOC-Copilot/actions/workflows/ci.yml/badge.svg)](https://github.com/nikhil2sharma/Telecom-AI-NOC-Copilot/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-REST%20API-009688)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-supported-4169E1)
![MCP](https://img.shields.io/badge/MCP-tools-7c3aed)
![License](https://img.shields.io/badge/License-MIT-green)

**Author: Nikhil Sharma**

A portfolio MVP demonstrating a secure-by-design alarm management API and an MCP interface for AI-assisted telecom operations. It uses synthetic lab data only. The AI-facing agent can read alarms and KPIs and submit action proposals; it cannot acknowledge, delete, approve, or execute operational changes.

> **Data and safety:** All included nodes, alarms, KPIs, and examples are synthetic. Do not add employer/customer information, production logs, real network identifiers, credentials, or confidential topology to this public repository.

## Architecture

```mermaid
flowchart LR
  C[MCP client] -- Streamable HTTP --> M[MCP tools]
  M -- REST + JWT / agent role --> A[FastAPI /api/v1]
  E[NOC engineer / API client] -- REST + JWT / engineer role --> A
  A --> D[(PostgreSQL or local SQLite)]
  T[LangGraph triage] -- REST + JWT / agent role --> A
  A -. pending proposal .-> E
  E -. human approval / rejection .-> A
```

## Implemented in this MVP

- Versioned FastAPI REST API at `/api/v1`, with OpenAPI docs at `/docs`.
- JWT authentication and role-based access for `agent` and `noc_engineer`.
- Alarm filtering, search, whitelisted sorting, pagination cap, acknowledgement, and soft deletion.
- Latest KPI lookup for synthetic lab nodes.
- Human-in-the-loop proposals with a four-eyes rule: the proposer cannot approve their own proposal.
- MCP tools for listing alarms, reading KPIs, and proposing actions through the authenticated REST API.
- LangGraph triage workflow (`agent/triage.py`): loads open critical/major alarms, checks the node KPIs against thresholds, and files one proposal per alarm with a playbook action and the KPI evidence. It skips acknowledged alarms and alarms that already have a pending proposal, and never approves or executes anything.
- Liveness/readiness endpoints, correlation IDs, structured request logs.
- Dockerfile, Docker Compose PostgreSQL setup, pytest suite, Ruff and GitHub Actions CI.

## Not implemented yet

These are roadmap items, not current capabilities: Alembic database migrations, Kafka event streaming, Redis caching/rate limiting, OpenTelemetry/Prometheus, Kubernetes/Helm deployment, vector search/RAG, and an LLM step inside the triage graph (the current triage rules are deterministic). The current app uses SQLAlchemy `create_all` for this learning MVP and is not presented as production-ready.

## Reproducible installs

Dependencies are pinned in the committed `uv.lock`. Use `uv sync --locked` so the lockfile is never changed; the Dockerfile uses the same lockfile.

## Prerequisites

- Python 3.11+
- `uv`
- Docker Engine with Docker Compose (for the PostgreSQL path)

## Local setup

1. Copy the example environment file and replace every `REPLACE_...` value with unique secrets. Do not share or commit `.env`.

   Windows PowerShell:
   ```powershell
   Copy-Item .env.example .env
   ```

   macOS/Linux:
   ```bash
   cp .env.example .env
   ```

2. Create a random JWT secret of at least 32 characters and unique passwords of at least 16 characters for the engineer and agent accounts. Set the same agent password in `SEED_AGENT_PASSWORD` and `NOC_AGENT_PASSWORD`. Never use the example placeholders as credentials.

3. Install dependencies, seed synthetic data, and start the API:

   ```bash
   uv sync --locked
   uv run python -m app.seed
   uv run uvicorn app.main:app --reload
   ```

4. Open `http://127.0.0.1:8000/docs`. Sign in with username `engineer1` or `noc-agent` and the password you configured in `.env`.

5. Run tests and lint:

   ```bash
   uv run pytest -q
   uv run ruff check .
   ```

## Docker Compose (PostgreSQL)

After configuring `.env` as above, run:

```powershell
docker compose up -d --build
docker compose exec api python -m app.seed
```

The API is available at `http://127.0.0.1:8002/docs`. To stop containers, run `docker compose down`. Persistent PostgreSQL data remains in the named volume unless explicitly removed.

## LangGraph triage

```mermaid
flowchart LR
  S([start]) --> L[load_alarms] --> K[check_kpis]
  K -- findings --> P[propose]
  K -- nothing to do --> R[report]
  P --> R --> X([end])
```

With the API running and seeded, run it with the agent account:

```bash
export NOC_AGENT_PASSWORD=...   # same value used for SEED_AGENT_PASSWORD
uv run python -m agent.triage
```

Example run on the seeded synthetic data:

```text
Alarms reviewed: 5
Proposals filed (pending approval): 5
- #1 alarm 1: Check SCTP association and S1 transport towards the eNB (MME-LAB-01)
- #2 alarm 4: Check Diameter peer state (CER/CEA, DWR/DWA) towards the PCRF (PGW-LAB-01)
- #3 alarm 2: Review attach reject causes and HSS/S6a reachability (MME-LAB-01)
- #4 alarm 3: Verify GTP-U echo responses and transport path to the peer (SGW-LAB-02)
- #5 alarm 5: Check NF profile and NRF reachability over the SBI (AMF-LAB-01)
```

It prints a short report. The proposals it files show up under `GET /api/v1/proposals` and still need a NOC engineer (not the proposer) to approve or reject them. Running it twice does not create duplicate proposals.

## MCP client configuration

Configure your MCP client to launch `mcp_server.py` from this repository. Provide `NOC_API`, `NOC_AGENT_USER`, and `NOC_AGENT_PASSWORD` through its local environment configuration. Do not paste passwords into README files, screenshots, issues, or chat messages.

The MCP server uses the low-privilege agent account. It can read and propose only; human approval remains a separate API action.

## API summary

| Method | Path | Access |
|---|---|---|
| POST | `/api/v1/token` | Public login endpoint |
| GET | `/api/v1/alarms` | Authenticated user |
| POST | `/api/v1/alarms` | `noc_engineer` |
| GET | `/api/v1/alarms/{id}` | Authenticated user |
| PATCH | `/api/v1/alarms/{id}/ack` | `noc_engineer` |
| DELETE | `/api/v1/alarms/{id}` (soft delete) | `noc_engineer` |
| GET | `/api/v1/kpis/{node}` | Authenticated user |
| POST / GET | `/api/v1/proposals` | Agent/engineer as authorized |
| POST | `/api/v1/proposals/{id}/approve` or `/reject` | `noc_engineer`, not the proposer |

## Roadmap

- [ ] Replace startup `create_all` with Alembic migrations before multi-worker/replica deployment.
- [ ] Add Kafka event streaming and alarm-to-incident correlation.
- [ ] Add Redis-backed caching and rate limiting.
- [ ] Add distributed tracing and metrics.
- [ ] Add Kubernetes/Helm deployment.
- [x] LangGraph-based triage workflow (rule-based).
- [ ] Add an LLM summary step to the triage graph and retrieval-augmented runbook lookup.
