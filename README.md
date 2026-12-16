# SP Traveler Tracker (STERIS)

Places, renews and supports sterile processing technicians at STERIS hospital customers in the US.

| Folder | What |
|---|---|
| `backend/` | FastAPI API, business rules, Celery jobs, AI assistant (Azure OpenAI GPT-5), MCP server |
| `frontend/` | React + Vite web app (light and dark themes, styled to the STERIS Corporate Style Guide: STERIS Blue `#6390C6`, Arial) |
| `deployment/` | Dockerfiles, docker-compose, `.env` templates, Azure Bicep |
| `docs/` | All documentation. Start at [docs/README.md](docs/README.md) |
| `wireframe/` | Working demo of the built app: every screen, form and the assistant work on sample data in the browser |

**Guides:** [Run locally](docs/LOCAL-SETUP.md) · [Deploy to Azure (ACR, Bicep, environment values)](docs/DEPLOYMENT-AZURE.md) · [Plan and decisions](docs/PLAN.md) · [Every setting explained](deployment/.env.example)

## Run locally (no Docker needed)

```bash
# 1. API (SQLite, local sign-in, console email, jobs run inline)
cd backend
python -m venv .venv && .venv/Scripts/activate      # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
cp ../deployment/.env.local ../deployment/.env
python -m app.seed --sample                          # migrations + fictional demo data
uvicorn app.main:app --reload --port 8000

# 2. Web app (another terminal)
cd frontend
npm install
npm run dev                                          # http://localhost:5173
```

Sign in with `admin@example.com` / `ChangeMe!123` (other demo users: `recruiter@`, `director@`, `viewer@`, `finance@example.com`, same password).
The assistant appears once `AZURE_OPENAI_ENDPOINT` (and a key, or an Azure login) is set.

Tests: `cd backend && pytest` · Lint: `ruff check app tests` · Web build: `cd frontend && npm run build`.

## Key behaviours

- **One account at a time:** a technician can have only one active placement (service check + database index).
- **Add technician** can place them on an account or open requisition right away, or start onboarding.
- **Assistant:** every action can be done by chat; changes wait for the user's confirmation. Prompt-injection attempts are blocked and logged.
- **MCP:** `python -m app.mcp_server` (stdio, `MCP_USER_EMAIL`) or `--http` (port 8001, `MCP_API_KEYS`).
- **Notifier:** combined report email, manual or scheduled; off until `NOTIFIER_ENABLED=true` (and `NOTIFIER_AUTO_SEND=true` for scheduling).

Full local guide with optional AI, worker, MCP, Docker and troubleshooting: [docs/LOCAL-SETUP.md](docs/LOCAL-SETUP.md). Deployment to Azure: [docs/DEPLOYMENT-AZURE.md](docs/DEPLOYMENT-AZURE.md).
