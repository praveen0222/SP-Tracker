# Deploy SP Traveler Tracker to Azure

Azure only, US region (default **East US 2**). One Bicep template creates everything. The app runs from **two container images** stored in **Azure Container Registry (ACR)**.

| Image | Container App | What it runs |
|---|---|---|
| `sptracker-api` (`deployment/backend.Dockerfile`) | `api-<prefix>` | FastAPI API. On start it runs migrations and creates the first admin. Internal only. |
| | `worker-<prefix>` | Celery worker + scheduler. Always exactly 1 replica. |
| | `mcp-<prefix>` | MCP server for AI agents, at `https://…/mcp`. Scales to 0 when idle. |
| `sptracker-web` (`deployment/frontend.Dockerfile`) | `web-<prefix>` | nginx: the React app, plus a proxy to the API and security headers. Public. |

**Resources the template creates in your resource group:**
- managed identity
- Log Analytics
- ACR
- Container Apps environment and the 4 apps
- Azure SQL (serverless, Microsoft Entra sign-in only)
- Storage account (private Blob container `credential-documents`)
- Azure Cache for Redis (TLS)
- Azure Communication Services email
- Key Vault

The apps reach SQL, Blob, ACR and Azure OpenAI through the **managed identity**, so they store no passwords.

---

## 0. What you need

- An Azure subscription, and rights to create resources and role assignments in a resource group (Owner, or Contributor + User Access Administrator).
- Rights in Microsoft Entra ID to create app registrations.
- **Azure CLI** 2.60+ (`az version`). Bicep comes with it.
- **Docker Desktop**, only if you build images on your PC. Option B in step 4 builds in Azure without Docker.

```powershell
az login
az account set --subscription "<subscription name or id>"
```

---

## 1. Create the two Entra app registrations (once per environment)

In the Azure portal, go to **Microsoft Entra ID → App registrations → New registration**.

**A. API registration ("SP Tracker API")**
1. Supported account types: *Accounts in this organizational directory only*.
2. **Expose an API**:
   - Set the Application ID URI to `api://<api-client-id>`.
   - **Add a scope** named `access_as_user` (who can consent: Admins and users).
3. **Manifest**: set `"requestedAccessTokenVersion": 2`. In the older manifest format this is `"accessTokenAcceptedVersion": 2`. The API only accepts v2 tokens.
4. Copy the **Application (client) ID**. This is `entraApiClientId`.

**B. Web registration ("SP Tracker Web")**
1. Platform: **Single-page application**. The redirect URI is the web app URL, which you only know after step 3. For now enter `http://localhost:5173`, and add the real one later.
2. **API permissions → Add → My APIs → SP Tracker API → `access_as_user`**, then **Grant admin consent**.
3. Copy the **Application (client) ID**. This is `entraSpaClientId`.

---

## 2. Azure OpenAI (GPT-5)

1. Create an **Azure OpenAI** resource in a **US region**, or use an existing one.
2. In **Azure AI Foundry → Deployments**, deploy the **GPT-5** model. The deployment name used by default is `gpt-5`.
3. Note:
   - the **Endpoint**, under Keys and Endpoint. This is `openAiEndpoint`.
   - the **resource name**. This is `openAiResourceName`, so Bicep can give the app access.
4. Optional but recommended: an **Azure AI Content Safety** resource for Prompt Shields. Its endpoint is `contentSafetyEndpoint`.

If the OpenAI resource is in **another resource group**, leave `openAiResourceName` empty. After step 3, grant the role by hand (see step 6).

---

## 3. Fill in the parameters and deploy the infrastructure

Edit `deployment/azure/main.parameters.json`:

| Parameter | What to put | Required |
|---|---|---|
| `location` | Azure region, e.g. `eastus2` | yes (default `eastus2`) |
| `prefix` | Short name used in resource names, e.g. `sptracker` or `sptracker-dev`. Use a different prefix or resource group per environment. | yes |
| `imageTag` | Image tag to run, e.g. `1.0.0`. Must match what you push in step 4. | yes |
| `entraApiClientId` | From step 1A | yes |
| `entraSpaClientId` | From step 1B | yes |
| `openAiEndpoint` | From step 2 | yes |
| `openAiDeployment` | GPT-5 deployment name | yes (default `gpt-5`) |
| `openAiResourceName` | OpenAI resource name if it is in **this** resource group, else empty | no |
| `contentSafetyEndpoint` | Content Safety endpoint, or empty | no |
| `seedAdminEmail` | Microsoft sign-in email (UPN) of the first admin | yes |
| `notifierEnabled` / `notifierAutoSend` | Leave `false` until the business agrees | yes |
| `entraTenantId` | Leave out: defaults to the tenant you deploy into | no |
| `mcpApiKeys` | **Secret. Don't put it in the file**; pass it on the command line (below) | no |

Create the resource group and deploy:

```powershell
az group create -n rg-sptracker -l eastus2

az deployment group create -g rg-sptracker `
  -f deployment/azure/main.bicep `
  -p "@deployment/azure/main.parameters.json"
# optional, secret: add   -p mcpApiKeys="<key>:<user@company.com>"
```

**The first deployment usually fails** at the Container Apps because the registry is still empty. That's expected: the registry now exists. Go on to step 4, then run the same command again.

Read the outputs. You need them in the next steps:

```powershell
az deployment group show -g rg-sptracker -n main --query properties.outputs
```

| Output | Use |
|---|---|
| `registry` | ACR login server, e.g. `acrsptrackerabc123.azurecr.io` |
| `webUrl` | The app's address. Add it as a redirect URI on the **web** app registration (step 1B). |
| `mcpUrl` | The address AI agents connect to |
| `identityClientId` / `identityPrincipalId` | The managed identity, for manual role grants |
| `sqlServer`, `storageAccount`, `emailSender` | For reference |

---

## 4. Build and push the images to ACR

Run these from the **repository root**, because both Dockerfiles use it as the build context. Use the **same tag** as `imageTag`.

```powershell
$ACR = "<registry output, without .azurecr.io>"     # e.g. acrsptrackerabc123
$TAG = "1.0.0"
```

**Option A: build in Azure (no Docker needed, recommended)**

```powershell
az acr build -r $ACR -t sptracker-api:$TAG -f deployment/backend.Dockerfile .
az acr build -r $ACR -t sptracker-web:$TAG -f deployment/frontend.Dockerfile .
```

**Option B: build locally with Docker and push**

```powershell
az acr login -n $ACR
docker build -f deployment/backend.Dockerfile  -t "$ACR.azurecr.io/sptracker-api:$TAG" .
docker build -f deployment/frontend.Dockerfile -t "$ACR.azurecr.io/sptracker-web:$TAG" .
docker push "$ACR.azurecr.io/sptracker-api:$TAG"
docker push "$ACR.azurecr.io/sptracker-web:$TAG"
```

On an Apple Silicon Mac, add `--platform linux/amd64` to `docker build`.

Then **run the step 3 deployment command again**. The apps pull the images with the managed identity (AcrPull). ACR admin user and passwords are not needed.

The web image needs **no build-time settings**: the browser reads the sign-in settings from the API at `/api/v1/auth/config`. One web image works in every environment.

---

## 5. First sign-in

1. Open `webUrl` and sign in with Microsoft as the `seedAdminEmail` user.
2. Go to **Admin → Users → Invite user** to add colleagues, using the email they sign in to Microsoft with, and give each a role. A Microsoft account alone is not enough: people must be invited in the app.
3. Go to **Admin → Lists** to check shifts, directors (with emails) and credential types.
4. Go to **Admin → Alert thresholds** to confirm 21 / 40 / 50 days.

---

## 6. Environment settings: what Bicep sets and what you may change

The Container Apps get their settings from Bicep. You do **not** upload a `.env` file to Azure. [deployment/.env.azure](../deployment/.env.azure) lists every value and where it comes from.

| Setting | Set by | To change it |
|---|---|---|
| `ENVIRONMENT=prod`, `AUTH_MODE=entra`, `DB_ENGINE=azuresql`, `STORAGE_BACKEND=azure_blob`, `EMAIL_PROVIDER=acs`, `CELERY_ALWAYS_EAGER=false` | fixed in Bicep | Don't. Production refuses to start without these. |
| `AZURE_SQL_SERVER`, `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_CLIENT_ID`, `REDIS_URL`, `ACS_CONNECTION_STRING`, `EMAIL_SENDER` | Bicep, from the resources it creates | Nothing to do |
| `APP_BASE_URL`, `CORS_ORIGINS` | Bicep (`webUrl`) | Edit `webFqdn` in `main.bicep` when you add a custom domain |
| `ENTRA_*`, `AZURE_OPENAI_*`, `CONTENT_SAFETY_ENDPOINT`, `SEED_ADMIN_EMAIL`, `NOTIFIER_*` | parameters file | Edit `main.parameters.json` and deploy again |
| `MCP_API_KEYS` | `mcpApiKeys` parameter (secret) | Deploy again with `-p mcpApiKeys=...` |
| AI limits, `LOG_LEVEL`, `MAX_UPLOAD_MB`, etc. | defaults in the code | Add them to `commonEnv` in `main.bicep`, or for a quick test: `az containerapp update -n api-<prefix> -g rg-sptracker --set-env-vars LOG_LEVEL=DEBUG` (a later Bicep deployment overwrites it) |

**Role grants you may need to do by hand**, for the managed identity (`identityPrincipalId`) under Access control (IAM) → Add role assignment:
- **Cognitive Services OpenAI User** on the Azure OpenAI resource, if `openAiResourceName` was left empty.
- **Cognitive Services User** on the Content Safety resource, if you use it.

**Generate an MCP key:**

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
# then: -p mcpApiKeys="<key>:<user@company.com>,<key2>:<other@company.com>"
```

---

## 7. Releasing a new version

```powershell
$TAG = "1.0.1"
az acr build -r $ACR -t sptracker-api:$TAG -f deployment/backend.Dockerfile .
az acr build -r $ACR -t sptracker-web:$TAG -f deployment/frontend.Dockerfile .
az deployment group create -g rg-sptracker -f deployment/azure/main.bicep -p "@deployment/azure/main.parameters.json" -p imageTag=$TAG
```

- Database migrations run automatically when the new API container starts (`python -m app.seed`).
- **Roll back:** deploy again with the previous `imageTag`. Migrations are not reversed automatically, so check `backend/migrations/versions` before rolling back across a migration.
- Use a new tag for every release. Re-using `latest` makes it unclear which code is running.

---

## 8. Go-live checklist

- [ ] Web redirect URI = `webUrl` (or the custom domain) on the web app registration.
- [ ] Company email domain verified in **Email Communication Services → Provision domains**, then `EMAIL_SENDER` updated (edit `main.bicep`). The default is an Azure-managed domain.
- [ ] Custom domain and certificate added to `web-<prefix>` (Container App → Custom domains), with `APP_BASE_URL`/`CORS_ORIGINS` and the redirect URI updated.
- [ ] Content Safety endpoint set (recommended).
- [ ] Notifier still off, or switched on with the business's agreement: `notifierEnabled=true` allows manual send, and `notifierAutoSend=true` allows scheduled sending. Then tick **Send automatically** in Admin → Notifier.
- [ ] Alerts on the Log Analytics workspace (failed jobs, 5xx errors) sent to the support team.
- [ ] Azure SQL backup retention agreed (default point-in-time restore: 7 days).
- [ ] Access reviewed: only the people who need it have the Admin role.

---

## 9. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Deployment fails at the Container Apps with an image pull error | Images not pushed yet, or the tag differs from `imageTag`. Push (step 4) with the same tag and deploy again. |
| API logs `Unsafe production configuration` | A required production value is wrong (see the fixed values in step 6). |
| Sign-in loops or shows `AADSTS50011` | Redirect URI missing on the **web** app registration. Add `webUrl`. |
| API returns 401 after a successful Microsoft sign-in | API registration not on v2 tokens (step 1A.3), wrong `entraApiClientId`, or the user hasn't been invited in Admin → Users. |
| Assistant says AI is not configured | `openAiEndpoint` empty, or the identity lacks **Cognitive Services OpenAI User** on the OpenAI resource. |
| `Login failed for user '<token-identified principal>'` | Azure SQL Entra admin not set to the identity. Deploy again; the template sets it. |
| Emails not delivered | Sender domain not verified or not connected to ACS; or the recipient domain rejects the Azure-managed domain. |
| Jobs never run | Check `worker-<prefix>` logs (`az containerapp logs show -n worker-<prefix> -g rg-sptracker`). It needs 1 running replica. |

Logs for any app: `az containerapp logs show -n api-<prefix> -g rg-sptracker --follow`, or open Log Analytics in the portal.
