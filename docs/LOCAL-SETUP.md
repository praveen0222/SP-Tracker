# Run SP Traveler Tracker on your PC

This runs the whole app locally with **no Azure account**:

- SQLite database
- email + password sign-in
- emails printed to the console instead of sent
- uploaded files saved to a local folder
- background jobs run inside the API, so no Redis is needed

Commands are for **Windows PowerShell**. macOS/Linux differences are noted.

---

## 1. Install the prerequisites

| Tool | Version | Check with |
|---|---|---|
| Python | 3.11 or newer | `python --version` |
| Node.js | 20.19+ or 22 (LTS) | `node --version` |
| Git | any | `git --version` |
| Docker Desktop | optional, only for section 7 | `docker --version` |

---

## 2. Configure

All settings live in one file: `deployment/.env`. Start from the local template:

```powershell
Copy-Item deployment\.env.local deployment\.env        # macOS/Linux: cp deployment/.env.local deployment/.env
```

That is enough to run. Every setting is explained in [deployment/.env.example](../deployment/.env.example).

`deployment/.env` is git-ignored. Never commit it.

---

## 3. Start the backend (API)

Open a terminal in the project folder:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1                    # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

python -m app.seed --sample                   # creates the database, reference lists and fictional demo data
uvicorn app.main:app --reload --port 8000
```

Check it is running:

- http://localhost:8000/healthz should return `{"ok": true}`.
- http://localhost:8000/api/docs is the interactive API documentation (not available in production).

**What `python -m app.seed` does:**
- Runs the database migrations (Alembic).
- Adds the reference lists and the first admin (`SEED_ADMIN_EMAIL`).
- `--sample` also adds fictional technicians, accounts and placements. Leave it out for an empty database. It is refused when `ENVIRONMENT=prod`.

**Starting over with a clean database:** stop the API, delete `backend/data/tracker.db`, and run the seed command again.

---

## 4. Start the frontend (web app)

In a **second terminal**:

```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173**. The dev server forwards `/api` calls to the API on port 8000. To point it at another API, set `VITE_API_PROXY` before running `npm run dev`.

### Demo sign-ins (after `--sample`)

| Email | Role |
|---|---|
| `admin@example.com` | Admin (everything, including Admin settings) |
| `recruiter@example.com` | Recruiter |
| `director@example.com` | Director (decides renewals) |
| `viewer@example.com` | Viewer (read only) |
| `finance@example.com` | Finance (sees pay and bill rates) |

The password for all of them is `ChangeMe!123` (`SEED_ADMIN_PASSWORD`).

---

## 5. Optional: turn on the AI assistant

The assistant and document reading need an Azure OpenAI resource with a GPT-5 deployment. Add these to `deployment/.env`:

```ini
AZURE_OPENAI_ENDPOINT=https://<your-resource>.openai.azure.com
AZURE_OPENAI_API_KEY=<key 1 from Azure portal > your resource > Keys and Endpoint>
AZURE_OPENAI_DEPLOYMENT=gpt-5
```

Instead of a key, you can leave `AZURE_OPENAI_API_KEY` empty and run `az login`. Your account then needs the "Cognitive Services OpenAI User" role on the resource.

Restart the API. The **Assistant** button and **Ctrl K** now appear in the app.

---

## 6. Optional: background worker, scheduled jobs and MCP

You only need these to test the real Celery setup or AI agents.

**Celery worker + scheduler.** This needs Redis, for example `docker run -p 6379:6379 redis:7-alpine`. Set `CELERY_ALWAYS_EAGER=false` in `deployment/.env`, restart the API, then in a third terminal:

```powershell
cd backend; .venv\Scripts\Activate.ps1
celery -A app.worker.celery_app worker -B --loglevel=INFO --pool=solo     # --pool=solo is needed on Windows
```

There are two scheduled jobs:
- `daily_maintenance`: every night at 00:30 Eastern.
- `notifier_tick`: every hour.

You can also run either job at any time from **Admin → Jobs → Run now**.

**MCP server (for AI agents):**

```powershell
# For a local agent such as Claude Desktop or VS Code: acts as one user
$env:MCP_USER_EMAIL="admin@example.com"; python -m app.mcp_server

# Over HTTP on http://localhost:8001/mcp: needs MCP_API_KEYS=<key>:<user email> in deployment/.env
python -m app.mcp_server --http
```

---

## 7. Optional: production-like stack with Docker

This runs the same images as Azure: nginx web, API, worker, Redis and (optionally) MCP.

```powershell
docker compose -f deployment/docker-compose.yml --env-file deployment/.env up --build
# web app: http://localhost:8080
docker compose -f deployment/docker-compose.yml --profile mcp up       # adds the MCP server on :8001
```

**Set first:** `APP_BASE_URL` and `CORS_ORIGINS` to `http://localhost:8080` in `deployment/.env`.

**Set for you by compose:** Redis and the worker. `CELERY_ALWAYS_EAGER` is set to false.

**Database:** the SQLite file lives in the `tracker-data` Docker volume. The API runs migrations and the seed when it starts, but sample data is not loaded. To add it:

```powershell
docker compose -f deployment/docker-compose.yml exec api python -m app.seed --sample
```

---

## 8. Tests and checks

```powershell
cd backend
pytest                     # API, business rules and AI guardrail tests
ruff check app tests       # lint

cd ..\frontend
npm run typecheck
npm run build              # production build into frontend/dist
```

---

## 9. Troubleshooting

| Problem | Fix |
|---|---|
| `Activate.ps1 cannot be loaded because running scripts is disabled` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, then activate again. |
| Web app shows errors such as "Request failed (502)" or fails to load data | The API isn't running on port 8000, or it stopped with an error. Check the API terminal. |
| Sign-in fails with the demo users | The sample data wasn't loaded. Run `python -m app.seed --sample`. |
| `Unsafe production configuration` on start | `ENVIRONMENT=prod` is set in `.env`. Use `local` on your PC. |
| No Assistant button | `AZURE_OPENAI_ENDPOINT` is empty, or `AI_ENABLED=false`. Restart the API after changing `.env`. |
| Emails don't arrive / show *suppressed* | Expected locally. `EMAIL_ENABLED=false` saves them without sending. Set `EMAIL_ENABLED=true` with `EMAIL_PROVIDER=console` to see them printed in the API terminal. |
| Notifier "Send now" is greyed out | Expected: `NOTIFIER_ENABLED=false`. Set it to `true` to test sending. |
| Signed out after a while | Expected: sessions end after `SESSION_IDLE_MINUTES` (60) without activity. |
| "Too many wrong passwords. This account is locked" | Wait 15 minutes, or reset the password in Admin → Users (that also unlocks it). |
| "Security check failed. Reload the page" | The page lost its CSRF token (for example the API restarted with a new `JWT_SECRET`). Reload and sign in again. |
| Word/Excel files show a plain table/text view instead of pages, or ".doc can't be previewed" | LibreOffice isn't installed on your PC. That's fine for development. To see real pages, install LibreOffice (or set `OFFICE_CONVERTER_PATH`). The Docker image includes it. |
| Port 8000 or 5173 already in use | Stop the other process, or use `--port 8010` and `$env:VITE_API_PROXY="http://localhost:8010"`. |
| Celery worker hangs on Windows | Add `--pool=solo`. |
