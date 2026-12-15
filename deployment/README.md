# Deployment files

| File | What it is |
|---|---|
| `backend.Dockerfile` | Image `sptracker-api`. One image runs the API, the Celery worker/scheduler and the MCP server, each with a different command. |
| `frontend.Dockerfile` | Image `sptracker-web`: the React build served by nginx. |
| `nginx.conf` | nginx config for the web image: `/api` proxy (`API_UPSTREAM`), security headers, CSP. |
| `docker-compose.yml` | Production-like stack on your PC: web, api, worker, redis, plus mcp with `--profile mcp`. |
| `.env.example` | **Every setting**, with what it does and where to get the value. |
| `.env.local` | Ready-to-run settings for your PC (no Azure). Copy it to `.env`. |
| `.env.azure` | Reference of what the app runs with in Azure and where each value comes from (Bicep or parameters). |
| `azure/main.bicep` | Creates all Azure resources: ACR, Container Apps, Azure SQL, Blob, Redis, email, Key Vault and Log Analytics. |
| `azure/main.parameters.json` | The values you fill in before deploying. |

**Guides:**
- Run on your PC: [docs/LOCAL-SETUP.md](../docs/LOCAL-SETUP.md)
- Deploy to Azure, push images to ACR, and see which settings to change: [docs/DEPLOYMENT-AZURE.md](../docs/DEPLOYMENT-AZURE.md)

Never commit `deployment/.env` or any file with real keys (they are in `.gitignore`).
