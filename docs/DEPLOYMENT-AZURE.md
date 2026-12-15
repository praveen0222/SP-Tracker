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
- Azure Communication Services email (or a company Microsoft 365 mailbox, section 6A)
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

## 1. Create the Entra app registration (once per environment)

Sign-in runs on the **server**: the API talks to Microsoft with a client secret, checks the result and gives the browser only an HttpOnly session cookie. No Microsoft token ever reaches the browser. That needs **one** app registration.

In the Azure portal, go to **Microsoft Entra ID → App registrations → New registration** ("SP Tracker"):

1. Supported account types: *Accounts in this organizational directory only*.
2. Redirect URI: platform **Web** (not "Single-page application"). The address is `https://<web app>/api/v1/auth/microsoft/callback`, which you only know after step 3 (Bicep output `entraRedirectUri`). For now leave it empty, or enter `http://localhost:5173/api/v1/auth/microsoft/callback` for local testing, and add the real one later.
3. **Certificates & secrets → New client secret**. Copy the **Value** (shown once). This is `entraClientSecret`. Note the expiry date: sign-in stops working when it expires.
4. Copy the **Application (client) ID**. This is `entraClientId`.
5. No API permissions are needed beyond the default `User.Read` (sign-in uses only `openid profile email`).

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
| `entraClientId` | From step 1 | yes |
| `entraClientSecret` | **Secret. Don't put it in the file**; pass it on the command line (below) | yes |
| `jwtSecret` | **Secret.** Signs the session cookie. Pass a fixed random value so people stay signed in across releases; if left out, every deployment makes a new one and signs everyone out | recommended |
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

$JWT = python -c "import secrets; print(secrets.token_urlsafe(48))"   # keep this value safe and reuse it

az deployment group create -g rg-sptracker `
  -f deployment/azure/main.bicep `
  -p "@deployment/azure/main.parameters.json" `
  -p entraClientSecret="<client secret from step 1>" jwtSecret="$JWT"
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
| `webUrl` | The app's address. |
| `entraRedirectUri` | Add it as a **Web** redirect URI on the app registration (step 1). |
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
| `ENVIRONMENT=prod`, `AUTH_MODE=entra`, `DB_ENGINE=azuresql`, `STORAGE_BACKEND=azure_blob`, `CELERY_ALWAYS_EAGER=false` | fixed in Bicep | Don't. Production refuses to start without these. |
| `AZURE_SQL_SERVER`, `AZURE_STORAGE_ACCOUNT_URL`, `AZURE_CLIENT_ID`, `REDIS_URL`, `ACS_CONNECTION_STRING` | Bicep, from the resources it creates | Nothing to do |
| `APP_BASE_URL`, `CORS_ORIGINS` | Bicep (`webUrl`) | Edit `webFqdn` in `main.bicep` when you add a custom domain |
| `ENTRA_TENANT_ID`, `ENTRA_CLIENT_ID`, `AZURE_OPENAI_*`, `CONTENT_SAFETY_ENDPOINT`, `SEED_ADMIN_EMAIL`, `NOTIFIER_*`, `EMAIL_ENABLED`, `EMAIL_PROVIDER`, `EMAIL_SENDER`, `EMAIL_REDIRECT_TO`, `GRAPH_TENANT_ID`, `GRAPH_CLIENT_ID` | parameters file (see 6A) | Edit `main.parameters.json` and deploy again |
| `GRAPH_CLIENT_SECRET` | `graphClientSecret` parameter (secret, stored in Key Vault) | Deploy again with `-p graphClientSecret=...`. Never put it in the parameters file. |
| `MCP_API_KEYS` | `mcpApiKeys` parameter (secret) | Deploy again with `-p mcpApiKeys=...` |
| `ENTRA_CLIENT_SECRET`, `JWT_SECRET` | `entraClientSecret`, `jwtSecret` parameters (secrets, in Key Vault) | Deploy again with `-p entraClientSecret=... jwtSecret=...` |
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

## 6A. Outgoing e-mail (nudges, renewal requests, report)

E-mail is **off by default** (`emailEnabled=false`). While it is off, every e-mail the app would send is saved under the record with the status *suppressed* and nothing leaves Azure. The app shows "e-mail is switched off" in the nudge and renewal drawers and on **Admin → Notifier**.

Choose how e-mail is sent with `emailProvider`:

| `emailProvider` | Sends from | Who sets it up |
|---|---|---|
| `acs` (default) | `DoNotReply@<Azure-managed domain>`, or a company domain you verify in **Email Communication Services → Provision domains** | Bicep creates everything |
| `graph` | A company Microsoft 365 mailbox, e.g. `sp-tracker@company.com`. Replies and Sent Items live in that mailbox. | STERIS IT (steps below) |

**What STERIS IT provides for `graph`:**

1. **A mailbox.** A shared mailbox is fine (no licence). → `emailSenderAddress`
2. **An app registration** in the company tenant: API permissions → Microsoft Graph → **Application** → `Mail.Send`, then **Grant admin consent**. → `graphClientId` (and `graphTenantId` if it is not the tenant you deploy into)
3. **A client secret** for it (Certificates & secrets → New client secret). → `graphClientSecret`. Or leave the secret empty and grant `Mail.Send` to the managed identity (`identityPrincipalId`) instead.
4. **An application access policy**, so the app can send only as that one mailbox (without it, `Mail.Send` allows sending as anyone). In Exchange Online PowerShell:

   ```powershell
   New-ApplicationAccessPolicy -AppId <client-id> -PolicyScopeGroupId <mailbox or mail-enabled group> -AccessRight RestrictAccess -Description "SP Tracker mail"
   Test-ApplicationAccessPolicy -AppId <client-id> -Identity <mailbox>   # should say Granted
   ```

**Turn it on** (parameters file, then deploy again):

```jsonc
"emailEnabled":       { "value": true },
"emailProvider":      { "value": "graph" },
"emailSenderAddress": { "value": "sp-tracker@company.com" },
"graphClientId":      { "value": "<client-id>" },
"emailRedirectTo":    { "value": "" }
```

```powershell
az deployment group create -g rg-sptracker -f deployment/azure/main.bicep `
  -p "@deployment/azure/main.parameters.json" -p graphClientSecret="<secret>"
```

**Test safely first:** set `emailRedirectTo` to your own address. Every e-mail then goes only to you, with `[TEST, meant for ...]` in the subject. Clear it before go-live.

Check the result in **Admin → Notifier → Status** (Outgoing e-mail On, provider, Sent from) and in the history of each nudge or renewal (sent / failed with the reason).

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

- [ ] Web redirect URI = `entraRedirectUri` (or `https://<custom domain>/api/v1/auth/microsoft/callback`) on the app registration.
- [ ] Client secret expiry noted in the support calendar; `jwtSecret` stored somewhere safe and passed on every deployment.
- [ ] E-mail decided (section 6A): `emailProvider` = `acs` with a verified company domain, or `graph` with the STERIS mailbox, app registration, consent and access policy in place. Tested with `emailRedirectTo`, which is then cleared.
- [ ] `emailEnabled=true` once the business agrees that people should receive e-mails.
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
| Microsoft shows `AADSTS50011` | The redirect URI on the app registration doesn't match. Add `entraRedirectUri` under platform **Web**. |
| Back on the sign-in page with "isn't set up for SP Tracker yet" | The person hasn't been invited in Admin → Users, or is inactive. |
| "We couldn't verify the sign-in" | Client secret wrong or expired (`AADSTS7000215` in the API log), or the sign-in took over 10 minutes. Create a new secret and deploy with `-p entraClientSecret=...`. |
| Everyone was signed out after a release | `jwtSecret` wasn't passed, so a new one was made. Pass the same value every time. |
| Assistant says AI is not configured | `openAiEndpoint` empty, or the identity lacks **Cognitive Services OpenAI User** on the OpenAI resource. |
| `Login failed for user '<token-identified principal>'` | Azure SQL Entra admin not set to the identity. Deploy again; the template sets it. |
| E-mails show *suppressed* | `emailEnabled` is false. Expected until go-live (section 6A). |
| E-mails show *failed*: `Microsoft Graph refused the e-mail (403)` | `Mail.Send` admin consent missing, or the application access policy doesn't include the sender mailbox. Run `Test-ApplicationAccessPolicy`. |
| *failed*: `(401)` or a sign-in error | Wrong `graphTenantId`/`graphClientId`, or the client secret expired. Create a new secret and deploy with `-p graphClientSecret=...`. |
| *failed*: `(404)` / `ErrorInvalidUser` | `emailSenderAddress` isn't a mailbox in that tenant. |
| E-mails sent (ACS) but not delivered | Sender domain not verified or not connected to ACS; or the recipient domain rejects the Azure-managed domain. |
| Jobs never run | Check `worker-<prefix>` logs (`az containerapp logs show -n worker-<prefix> -g rg-sptracker`). It needs 1 running replica. |

Logs for any app: `az containerapp logs show -n api-<prefix> -g rg-sptracker --follow`, or open Log Analytics in the portal.
