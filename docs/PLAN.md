# SP Traveler Tracker — Re-engineering Plan

**Status:** v0.2 · build started 15 Dec 2026 (backend, frontend and deployment in place)
**Sources:** `SP-Traveler-Tracker-Discovery.pdf` (22 slides) + a read-only walk-through of every route and form of the live app (tracker.tekgomed.com, admin login, 15 Dec 2026; all write requests were blocked during the walk-through)
**Brand:** STERIS Corporate Style Guide · STERIS Blue `#6390C6` (identity) · accent Blue `#0072B2` (buttons and links, for contrast) · Arial · `steris-logo.svg` (light UI) / `steris-logo-dark.svg` (dark UI) / `steris-logo-white.svg` (on blue)
**Wireframe / demo:** `wireframe/index.html` (open in a browser; no build step). Every screen, form, filter and the assistant work on sample data kept in the browser.

> Way of working: **wireframe → review & change → freeze screens → build real code.**
> Coding started on 15 Dec 2026 at the product owner's request.

### Decisions taken when coding started (15 Dec 2026)
| Topic | Decision |
|---|---|
| Region / hosting | **US**, **Azure only** (Container Apps, Azure SQL, Blob, Redis, ACS email, Key Vault). Business time zone `America/New_York`, dates MM/DD/YYYY. |
| AI model | **Azure OpenAI GPT-5** (deployment name `gpt-5`), managed identity in Azure. |
| Jobs | Keep jobs few: **2 scheduled** (daily maintenance, hourly notifier tick) + 2 on-demand tasks. |
| Notifier | One **combined report email**, sent automatically (daily/weekly at a set hour) or manually; configured in Admin → Notifier. Env switches `NOTIFIER_ENABLED` and `NOTIFIER_AUTO_SEND` default to **false**. |
| Storage | Storage layer for credential uploads: local disk (dev) or Azure Blob (prod), with file-signature checks. |
| Add technician | Can **link to an account or an open requisition** (place now, or start onboarding). |
| One account at a time | A technician can have only **one active placement** (Inbound / On Site / Outgoing), enforced in the service layer **and** by a filtered unique index in the database. |
| Assistant | Chat that can do **every action**, answers in sanitised HTML, professional tone, personalised to the user and role; every change waits for the user's confirmation. |
| Agents | **MCP server** exposing the same tools and rules to external agents. |
| Safety | Prompt-injection detection and blocking on user input, record data and documents (see §7). |

---

## 1. Business objective

tekgo supplies certified **Sterile Processing Department (SPD) technicians** to STERIS hospital customers on fixed-term contracts (median ≈ 6 months, travel or local).
Revenue depends on two things:

1. **Keeping slots filled**: every open slot at a hospital is lost revenue.
2. **Renewing contracts on time**: a missed renewal becomes a gap or a lost tech.

The current tracker records *who is where until when*. It does that poorly at scale: it loads the whole database into the browser, silently truncates at 1,000 rows, leaves statuses stale and stores free-text data. Nothing runs in the background, so every alert and nudge depends on a person remembering it.

**Target:** a staffing operations platform where the **server owns the rules** and **jobs do the remembering**. AI does the tedious reading and writing, and a person approves the result.

### Success measures (proposed KPIs)
| Measure | Today | Target |
|---|---|---|
| Placements with a stale status (past end, still On Site) | ≈170 | 0, enforced by the nightly job |
| Renewal decision made ≥21 days before end | unknown | ≥90% |
| Credential records complete and accurate | ≤40% visible (truncation) | 100% visible, expiries tracked |
| Fill rate / time-to-fill | not measured | measured on the dashboard |
| Weekly active users (activity log) | 11 events in Nov | growing, so work moves off spreadsheets |

---

## 2. Users & roles

| Role | Login | Can do |
|---|---|---|
| **Admin** | yes | Everything; users, lists, thresholds, jobs, AI settings |
| **Recruiter** | yes | Requisitions, pipeline, technicians, credentialing, placements (no pay/bill rate unless granted) |
| **Director** | **yes (new)** | Read their region's placements; approve or decline renewals from an email link or the app |
| **Viewer / Finance** | yes (new, later) | Read-only and reports; Finance sees pay/bill and margin |
| Facility POC | no (Phase 3 portal) | Receives renewal emails; contact stored on the account |
| Technician | no (Phase 3 portal) | Receives nudges (email/SMS) and uploads documents via a secure link |

Field-level masking: **pay/bill rates**, **termination reasons**, **background/medical results** are visible only to roles granted them.

---

## 3. End-to-end process (7 stages) → screens

| # | Stage | Screen(s) in wireframe | Automation added |
|---|---|---|---|
| 01 | Demand: an account has open slots or a tech is leaving | Accounts, Dashboard | Slot gap auto-computed; a declined renewal auto-suggests a replacement requisition |
| 02 | Requisition | Requisitions | Structured shift; **AI candidate match** |
| 03 | Recruit | Recruitment (Kanban) | AI résumé parse → lead; stage SLAs |
| 04 | Onboard / credential | Credentialing | **Real nudges** (email/SMS via Celery); **AI document extraction** |
| 05 | Place | Placements, Technician profile | State machine; server validation (no overlap, dates sane) |
| 06 | Monitor | Dashboard, Days off (RDO), Technician profile | Nightly KPI snapshot; data-quality scan |
| 07 | Renew / exit | Renewals | 50/40/21-day alert job; director approve/decline; **AI-drafted emails**; auto roll-over |

Loop: Declined / Terminated → "Create replacement requisition?" (one click, pre-filled).

---

## 3a. Current app: observed inventory (what to keep, what to change)

Live counts on 15 Dec 2026: 498 technicians (472 Active, 345 Unassigned, 24 Prospect, 2 Terminated) · 568 placements (316 "On Site", but only 127 shown as Active) · 69 accounts · 26 alerts · 1 requisition · 0 leads · 1 credentialing record · 9 active users.

| Route (current) | What it has | Keep | Change in the new design |
|---|---|---|---|
| **Dashboard** | 9 clickable KPI tiles (On site, Tech requisitions, Recruiting, Open slots, Credentialing, Inbound, Unassigned, Expiring ≤21d, ≤40d); "Expiring within 21 days" list; recruiter activity (24h/7d/30d) | Tiles that click through, expiry list | Becomes **Home**: "Today's actions" queue first, then 4 KPIs with trends, AI daily brief, contract-end chart |
| **Technicians** | Card grid, chips Active/Unassigned/Prospect/Terminated, search; modal with tabs Info · Credentials · Competency · RDO Log · History · Activity · Notes | All tabs; card badges (site, end date, credentials, RDO) | Full **profile page** (not a modal); table/card toggle; server paging; contradictory badges fixed ("Ends 2026-11-13" next to "No active assignment") |
| Technician fields | name, email, phone, home city/state, status, preferred shift (free text), travel radius (free text), pay rate, bill rate, general notes | all | Preferred shift → shift picker; radius → number in miles; pay/bill masked by role |
| Technician → Credentials | per type: status, completed date, expiry date | | + document upload, AI extraction, expiry alert |
| Technician → Competency | New-hire competency, Annual competency (Not completed / date) | | Feeds the 30/60-day competency alert |
| **Active** | Critical/Urgent/Heads-up banners (name lists); 12 status counter chips; search, status and account filters; "Show History"; table: Technician, Account, Director, Days left, Contract end, Schedule (M–Su), Shift, RDO next 14d, Status, Comments; Edit Record modal | Table columns, banners, quick filters | Renamed **Placements**; status chips collapse to 5 statuses; renewal work moves to the **Renewals** board |
| Placement form | technician, account, director, start/end, day toggles, shift (63-item dropdown), status, quick comment, notes | | Shift = start/end time picker with presets; status changes only through allowed transitions |
| **Accounts** | Cards: open slots / fully staffed, headcount x/y, On site, Inbound, Pending, creds pending, POC; Edit, +Tech, Detail → (Kanban: On Site · Outgoing · Inbound · Credentialing/Pending · Renewals; pending credential chips per tech) | Card + Kanban detail | Account page with tabs (Staff board, Requirements, Contacts, Requisitions, History); POC becomes a contacts list |
| **Requisitions** | Open/Filled/Cancelled/All; form: account, shift days, shift type, scheduling notes, Weekend/On-call flags, type New/Replacement (+ replacing whom), employment type, stipends (M&I, housing, hourly), requested start date | all fields | + AI candidate match, one-click "create from declined renewal" |
| **Recruitment** | Kanban Contacted → Interested → Screened → Offer Sent → Prospect; lead form: name, phone, email, city, state, stage, hire type, start/end, source, recruiter, linked requisition, quick note (copied to Credentialing on Offer Accepted) | | Drag-and-drop; "Offer accepted" → auto-creates technician + onboarding record |
| **Credentialing** | Table: Technician, Facility, Recruiter, Start date, Status (+Local/Travel), Background, Medical, Competency (each with **Nudge**), Notes; filters recruiter/facility/status; form: tech, recruiter, facility, start date, employee status, employment type, 3 check statuses, note | | Renamed **Onboarding**; Nudge really sends (email/SMS), with history; progress bar per hire |
| **Reports** | Activity report: window (24h/7d/30d), recruiter, action type (Status changes, Stage changes, Notes, Tags added/removed, Updates, Created) | Activity report | + Business reports: fill rate, renewal rate, contracts ending, credential compliance, export |
| **Admin** | Users & Access (name, email, role Recruiter/Admin, force new password, deactivate) · Accounts list · Lists & Tags (Directors name/email/phone, 63 Shift Types, credential types, tags) · Alert Thresholds | all | + roles Director/Viewer/Finance, SSO, **Jobs**, **AI**, **Data quality** |
| Header | "⚠ 26 alerts" badge, user email, Sign out, "?" help | | Notification centre (alerts + job results), theme toggle, Ask AI (Ctrl+K) |

**Additional findings from the walk-through** (on top of slide 17):
- 12 placement statuses, 6 of them renewal sub-steps (Waiting for Renewal, Renewal Sent, Cust Renewal Pending, Renewal Signed, Cust Renewal Approved, Cust Renewal Declined). People use 4 of them.
- Duplicate account names ("UAB-ST Vincent" / "UAB-St Vincent's") and a "Test" account in the production lists.
- **All 9 directors have no email**, so renewal escalations cannot be sent today. Collecting director emails is a migration prerequisite.
- Admin rights held by test/personal-domain logins (`@test.com`, `@gmail.com`): review at cut-over; SSO removes this class of problem.
- Requisitions already have "Scheduling notes" and stipends; leads already link to requisitions. The model is right, it is simply not used.

---

## 4. Target architecture

```
┌────────────────────┐   HTTPS/JSON   ┌────────────────────────┐
│ frontend/ (React)  │ ─────────────► │ backend/ FastAPI (API) │──► DB: SQLite | Azure SQL
│ Vite SPA, nginx    │ ◄───────────── │ rules, RBAC, audit     │
└────────────────────┘                └──────────┬─────────────┘
         ▲  Entra ID SSO (server-side, cookie)   │ enqueue
         │                                ┌──────▼──────┐     ┌──────────────┐
         │                                │   Redis     │◄────│ Celery Beat  │ schedules
         │                                └──────┬──────┘     └──────────────┘
         │                                ┌──────▼──────────────┐
         │                                │ Celery worker+beat  │──► Email (Azure Communication Services)
         │                                │ jobs, alerts, AI    │
         │                                └──────┬──────────────┘──► Azure OpenAI (GPT-5)
         │                                       └──────────────────► Blob storage (documents)

 AI agents ──MCP (API key → user)──► backend/ MCP server ── same tool registry, rules and audit as the web app
```

### Stack (as built)
| Layer | Choice | Why |
|---|---|---|
| Frontend | **React 19 + TypeScript + Vite**, React Router, TanStack Query, CSS-variable theme tokens ported from the wireframe, DOMPurify | A separate SPA served by nginx; light/dark via tokens; server-side pagination built in. (The deck suggested Next.js; with a separate FastAPI backend a Vite SPA is simpler.) |
| Backend | **Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic** | Typed API, one ORM for both databases, migrations |
| Jobs | **Celery 5 + Redis** (broker + result backend), **Celery Beat** | Scheduled and async work; Redis = Azure Cache for Redis in prod |
| Auth | **Microsoft Entra ID (SSO)**, signed in on the server (code flow + PKCE); the browser holds only an HttpOnly session cookie. Local email/password for dev only | STERIS is a Microsoft shop (to be confirmed) |
| Files | Local volume (dev) → **Azure Blob Storage** (prod) | Credential documents |
| Email | Console (dev) → **Azure Communication Services** | Nudges, renewal requests, combined report |
| AI | **Azure OpenAI GPT-5** (`openai` SDK, `AzureOpenAI` client), MCP server (`mcp` SDK) | See §7 |

---

## 5. Database strategy: SQLite **or** Azure SQL

One codebase, chosen by `.env`:

```env
DB_ENGINE=sqlite                       # or: azuresql
SQLITE_PATH=/data/tracker.db
AZURE_SQL_SERVER=xxx.database.windows.net
AZURE_SQL_DB=sptracker
AZURE_SQL_AUTH=sql                     # sql | managed_identity
AZURE_SQL_USER=... / AZURE_SQL_PASSWORD=...
```

`backend/app/db/session.py` builds the URL:
- SQLite: `sqlite:///{SQLITE_PATH}`, with `PRAGMA journal_mode=WAL`, `foreign_keys=ON` and `busy_timeout=5000` on connect.
- Azure SQL: `mssql+pyodbc://…?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes`, `pool_pre_ping=True`, retry on transient errors (serverless auto-pause). Managed identity uses `Authentication=ActiveDirectoryMsi`.

**Portability rules (both engines must pass the same test suite):**
| Avoid | Use instead |
|---|---|
| Postgres arrays (`schedule[7]`) | 7 boolean columns `sun…sat`, or a bitmask int |
| Native enums | `String(32)` + `CHECK` constraint + Python `Enum` |
| JSONB operators | SQLAlchemy `JSON` (TEXT on SQLite, NVARCHAR(MAX) on Azure SQL); no querying inside JSON |
| DB-specific UUID | SQLAlchemy `Uuid` type |
| Naive datetimes | UTC `DateTime(timezone=True)`; contract dates are `Date` |
| `ILIKE`, `RETURNING` quirks | `func.lower()` comparisons; ORM-level fetch |
| Case-sensitive uniqueness assumptions | Azure SQL default collation is case-insensitive: normalise emails/names to lowercase |

- Alembic with `render_as_batch=True` (SQLite needs it for ALTER).
- **SQLite = dev, demo and single-user pilot only.** Celery workers and the API writing concurrently will contend for the lock (WAL helps). **Azure SQL is the production target.**
- Celery results go to **Redis**, never to the app DB.
- CI runs the test suite against both engines (SQLite in-process; Azure SQL Edge / SQL Server 2022 container).

---

## 6. Target data model (normalized; fixes slide 14 & 17)

| Table | Key fields | Notes / fixes |
|---|---|---|
| `users` | email, name, role, entra_oid, is_active | roles: admin, recruiter, director, viewer, finance |
| `directors` | name, region, email, user_id? | can now log in |
| `accounts` | name, address, city, state, open_slots, headcount_target, facility_deadline, archived | name required; "Test" account removed |
| `account_contacts` | account_id, name, email, phone, is_primary | POC no longer a free-text field |
| `account_credential_requirements` | account_id, credential_type_id | per-facility sets (e.g. MUSC ORC) |
| `shifts` | label, start_time, end_time, days_mask, on_call, weekend | **63 free-text entries → structured**, de-duplicated |
| `technicians` | name, email, phone, home_city, home_state, workforce_status, pay_rate*, bill_rate*, termination_reason* | *masked fields |
| `credential_types` | name, expires, validity_months, alert_days | CRCST and annual competency expire |
| `technician_credentials` | tech, type, status, completed_on, expires_on, document_id, verified_by | **paged server-side: no 1,000-row cap** |
| `documents` | owner, blob_path, mime, ai_extracted (JSON), review_status | evidence uploads |
| `requisitions` | account, type (new/replacement), replaces_placement_id, shift_id, start_date, employment_type, stipends, status | |
| `leads` | requisition, technician, recruiter, stage, stage_changed_at | Kanban |
| `onboarding_checks` | technician, account, recruiter, check (background/medical/competency), status, scheduled_on, outcome, last_nudged_at | replaces 1-row `credentialing_records` |
| `placements` | tech, account, director, shift, sun…sat, start_date, end_date, employment_type, status, pay/bill | **state machine** |
| `placement_extensions` | placement, old_end, new_end, approved_by | extensions as records |
| `placement_status_history` | placement, from, to, by (user or `system:job`), at, reason | |
| `rdo_entries` | tech, placement, start, end, days (computed, `CHECK days>0`) | no negative counts |
| `alerts` | kind, severity, entity, due_on, status (open/ack/resolved/snoozed), assignee | created by jobs |
| `notifications` | channel, to, template, body, status, sent_at, error | real nudges and digests |
| `tags`, `entity_tags`, `notes` | polymorphic (entity_type + id) | |
| `audit_log` | entity, action, before/after JSON, actor, at, ip | **written by the server only** |
| `settings` | key, value | thresholds 21/40/50, competency 30/60, grace days |
| `job_runs` | job, started, finished, status, counts, error | Admin → Jobs screen |
| `ai_runs` | feature, entity, model, tokens in/out, latency, accepted_by, outcome | AI audit & cost |
| `kpi_snapshots` | date, metric, dimension, value | trend charts |

### Placement status + renewal stage (replaces the 12 mixed statuses)
Two separate fields, so one dropdown no longer mixes "where is the tech" with "where is the paperwork":

**`status`** (5): `Inbound → On Site → Outgoing → Completed`, plus `Terminated` (from any active status, reason required).
**`renewal_stage`** (only while On Site and within 50 days of the end date):
`Due → Asked Customer → Customer approved → Tech signed → Extended` or `Customer declined` (→ status Outgoing, replacement suggested)

| Old status (live data) | New status | New renewal stage |
|---|---|---|
| On Site | On Site | none |
| Inbound / Pending | Inbound | none |
| Waiting for Renewal | On Site | Due |
| Renewal Sent / Cust Renewal Pending | On Site | Asked Customer |
| Cust Renewal Approved | On Site | Customer approved |
| Renewal Signed | On Site | Tech signed |
| Cust Renewal Declined | Outgoing | Customer declined |
| Outgoing / Completed / Terminated | same | none |

Jobs: start date reached → On Site; end date passed with no extension → **Past end, needs review** flag (not a status), auto-Completed after N grace days.
"Extended" creates a `placement_extensions` row and moves the end date. Transitions are validated in `backend/app/domain/placements.py`, and the UI only offers transitions that are allowed.

---

## 7. Where AI is used (and where it is **not**)

Principle: **AI proposes, a human approves, the server records.** No AI output changes a record without a click. Every call is logged in `ai_runs`.
Background and medical results, SSNs and pay data are **never sent** to the model.

| # | Feature | Where | How | Runs as | Priority |
|---|---|---|---|---|---|
| A1 | **Shift normalisation**: "7a-330p" → 07:00–15:30 | Migration + Admin → Lists | Structured output (JSON schema) per free-text shift; admin reviews a merge table | Celery task (one-off + on new entry) | **P1** (needed for migration) |
| A2 | **Data-cleansing assistant**: duplicate techs/accounts, year typos (0026), suspicious RDOs | Admin → Data quality | Rule engine flags issues first; AI suggests the fix and an explanation | Weekly Celery job | P1 |
| A3 | **Credential document extraction**: CRCST certificate / competency PDF → number, holder, issue/expiry | Credentialing, Technician → Credentials | PDF text or image to GPT-5 → structured fields + confidence; recruiter confirms | Celery task on upload | **P1** |
| A4 | **Renewal & nudge email drafting** to director, facility POC or tech | Renewals, Credentialing | Template + record context → draft; user edits and sends | Sync API call (fast) | **P1** |
| A5 | **Ask the tracker**: "who ends at UPMC in the next 30 days?" | Global Ask AI (Ctrl+K) | Tool use over **read-only, RBAC-checked API functions** (no raw SQL) | Sync API, streaming | P2 |
| A6 | **Candidate matching** for a requisition | Requisitions → Match | Deterministic score (distance, shift fit, credentials, availability) **ranks**; AI writes the "why" and risks | Celery task | P2 |
| A7 | **Daily brief / digest**: risks today, renewals at risk, stalled onboarding | Dashboard card + email | Summarise the KPI snapshot and alerts | Celery Beat 06:30 | P2 |
| A8 | **Technician summary**: placements, notes and activity in 4 lines | Technician profile | Summarise | Sync, cached | P3 |
| A9 | **Résumé → lead** parsing | Recruitment | Structured extraction | Celery task | P3 |

**Not AI** (deterministic code, for auditability): status transitions, alert thresholds, expiry dates, KPIs, permissions and match **scores**.

**Assistant & agents (A10, built)**
- **Chat assistant** (floating button, Ctrl K, and the Assistant page). It can answer questions and prepare **every action** in the app: add technicians (with the account/requisition link), place, change status, move renewals and extend contracts, open requisitions, move candidates, start/update onboarding, nudge new hires, ask customers to renew, log days off, add notes, update credentials, and send the combined report.
- **Reads** run immediately. **Writes** become a *pending action* with a one-line summary; nothing changes until the user clicks **Confirm**. Confirmation re-checks ownership, expiry (30 min), role and business rules.
- Replies are **HTML** (tables, lists, status pills, in-app links) cleaned twice: an allow-list on the server (nh3) and DOMPurify in the browser. Only relative in-app links survive.
- **Personalised prompt** (`backend/app/ai/prompts/system.md`): identity, the person (name, role, focus, permissions, tone and detail preferences, today's date, current page), behavioural guidelines, tasks, services (the tools their role may use), how changes work, guardrails and output format.
- **MCP server** (`python -m app.mcp_server`, stdio or HTTP on :8001/mcp): the same registry. An API key maps to a user; writes return a confirm link into the web app.

**Guardrails (layered)**
1. *Input:* rule-based detector (instruction override, role hijack, jailbreak phrases, prompt exfiltration, fake chat delimiters, confirmation bypass, privilege claims and escalation, bulk destruction, SQL/script, encoded payloads, hidden Unicode) plus **Azure AI Content Safety Prompt Shields**. Blocked messages never reach the model; they are stored as flagged, audited (`security.prompt_injection`) and shown in Admin → AI.
2. *Data:* every string coming back from tools (record text) and from uploaded documents is scanned; anything that looks like instructions is redacted before the model sees it. Tool output is fenced as `<data>`.
3. *Output:* a canary token and section fingerprints detect system-prompt leakage (the reply is withheld); HTML allow-list.
4. *Limits:* role-filtered tools, AI-safe views (no contact details, rates or screening detail), per-user rate limit, input length cap, tool-round cap, human confirmation for every write, full audit with channel (web / assistant / mcp / system).

**Model & hosting**
- **Azure OpenAI GPT-5** via the `AzureOpenAI` client (`reasoning_effort` low by default), API key locally or **managed identity** in Azure. Strict JSON-schema output for document extraction.
- A separate deployment can be set for extraction (`AZURE_OPENAI_EXTRACTION_DEPLOYMENT`).
- Usage, tokens and blocked attempts are recorded in `ai_runs` and shown in Admin → AI.

---

## 8. Celery jobs (Beat schedule, all times in the configured US time zone)

Kept deliberately small.

| Job | When | Does |
|---|---|---|
| `daily_maintenance` | daily 00:30 | Rolls statuses by date (Inbound→On Site; past end → *needs review*; auto-complete after the grace days; opens the renewal window) and refreshes all alerts (contract expiry, past end, credential expiry, competency due). |
| `notifier_tick` | hourly at :05 | Sends the **combined report email** when `NOTIFIER_ENABLED` and `NOTIFIER_AUTO_SEND` are true, auto-send is on in Admin → Notifier, and the configured day/hour has come (once per day). |
| `send_notification` | on demand | Delivers a queued email (retries with backoff). |
| `extract_document` | on upload | AI reading of a credential document (A3); suggestions only. |

The report can also be sent manually (Admin → Notifier → Send now, or via the assistant), which still requires `NOTIFIER_ENABLED=true`. Every job is idempotent, records itself in `job_runs` and can be re-run from Admin → Jobs.

---

## 9. Repository layout (as built)

```
Teckgo/
├── docs/PLAN.md
├── wireframe/                 clickable HTML prototype
├── frontend/                  React + Vite + TS (npm run dev | build)
│   ├── public/                logos, favicon, theme.js
│   └── src/  App.tsx · api.ts · auth.ts (cookie session; Microsoft or local) · components/ (Shell, Assistant, ui) · pages/ (one per screen)
├── backend/
│   ├── app/
│   │   ├── api/v1/            auth, operations, accounts, documents, admin, chat
│   │   ├── core/              config, security, rbac, deps, timeutil
│   │   ├── db/                session (sqlite | azuresql + managed identity)
│   │   ├── models/            SQLAlchemy models
│   │   ├── schemas/           Pydantic inputs (US state/phone validation)
│   │   ├── domain/            business rules: ops, alerts, messaging, settings
│   │   ├── services/          storage, email, notifier, audit
│   │   ├── ai/                guard, client (GPT-5), tools, prompting, agent, actions, extraction, prompts/
│   │   ├── worker/            celery_app (2 scheduled jobs), tasks
│   │   ├── templates/         email templates (report, message)
│   │   ├── mcp_server.py      MCP server
│   │   └── seed.py            migrations + reference data (+ --sample fictional data)
│   ├── migrations/            Alembic (works for SQLite and Azure SQL)
│   └── tests/                 pytest (rules, API, AI guardrails, chat, MCP)
└── deployment/
    ├── backend.Dockerfile     python:3.11-slim + msodbcsql18 (api, worker, mcp)
    ├── frontend.Dockerfile    node build → nginx
    ├── nginx.conf             SPA + /api proxy + security headers (CSP)
    ├── docker-compose.yml     redis, api, worker(+beat), web, mcp (profile)
    ├── .env.example · .env.local · .env.azure
    └── azure/main.bicep       Container Apps, Azure SQL, Blob, Redis, ACS, Key Vault (US regions)
```

### API (v1, as built)
`/auth/config` · `/auth/login` (local only) · `/auth/microsoft/start|callback` · `/auth/logout` · `/me` (+`/preferences`) · `/dashboard` · `/technicians` (+`/{id}`, `/credentials/{type}`, `/documents`, `/activity`) · `/placements` (+`/status`, `/renewal`, `/renewal-request`, `/replacement`) · `/renewals` · `/accounts` (+`/contacts`) · `/requisitions` (+`/matches`) · `/leads` (+`/stage`) · `/onboarding` (+`/nudge`) · `/rdo` · `/notes` · `/alerts` · `/documents/{id}` (+`/view`, `/view/pages/{n}`, `/extract`; view only, no download) · `/reports/activity|business` · `/admin/users|lists|settings/thresholds|notifier(+/preview, /send-now)|jobs|ai-usage|audit|notifications` · `/assistant/status|messages|sessions|actions(+confirm/cancel)`

## 10. Delivery phases

| Phase | Scope | Output |
|---|---|---|
| **A: Wireframe (now)** | All screens clickable, light/dark, sample data, AI/job annotations | `wireframe/index.html`; iterate until signed off |
| **B: Foundations** | Repo scaffold, Docker, settings, DB switch (SQLite/Azure SQL), Alembic, auth (dev + Entra), RBAC, audit, CI on both DBs | Running empty shell with login |
| **C: Core parity** | Accounts, technicians, credentials, placements + state machine, RDO, dashboard, renewals, reports | Replaces the current tool |
| **D: Automation** | Celery Beat jobs, notifications, nudges, digests, Admin → Jobs | Stale statuses fixed for good |
| **E: AI P1/P2** | A1–A7 with feature flags and `ai_runs` | |
| **F: Migration** | Supabase export → transform (A1/A2) → load → 2–4 week parallel run with reconciliation → cut over | |
| **G: Expand** | Requisition→ATS depth, financials/margin, tech & facility portals, HRIS/payroll integrations | |

---

## 11. Traceability check: every discovery finding has an owner

| Finding (slide 17) | Addressed by |
|---|---|
| 1. Silent 1,000-row truncation | Server-side paging on every list; counts come from SQL `COUNT`, not the browser |
| 2. ≈170 stale "On Site" statuses | State machine + `placements.roll_status` job + *Past End – Review* queue |
| 3. Data quality (shifts, negative RDO, 0026, blank names, test data) | Structured shifts (A1), DB `CHECK` constraints, date validation, `dq.scan` (A2), migration cleanse |
| 4. Unused modules | Kept but simplified; open question Q2 decides whether to keep Requisitions, Recruitment and Credentialing in Phase C or move them to G |
| 5. Declining usage | Faster UI (paged), director logins, emailed digests, nudges that actually send |
| 6. Nudges are manual | `notifications` + `notify.send_pending` + `onboarding.auto_nudge` + AI drafts |
| 7. Security model in RLS only | FastAPI RBAC on every endpoint; server-written audit; Entra SSO |
| 8. Sensitive data | Field-level masking by role; screening data excluded from AI; retention job |

Screens vs modules (slide 9): Dashboard ✓ · Technicians ✓ · Active/Placements ✓ · Accounts ✓ · Requisitions ✓ · Recruitment ✓ · Credentialing ✓ · Reports ✓ · Admin (Users, Lists & tags, Thresholds) ✓. **New:** Renewals, Days off, Admin → Jobs / AI / Data quality, Ask AI.
Reference data (slide 12): 8 credential types, 4 tags, 6 onboarding outcomes and thresholds 21/40/50 + 30/60 are all represented in the wireframe.

---

## 12. Open questions (need answers before Phase B)

1. **SSO:** Entra ID tenant: tekgo's or STERIS's? Will directors log in?
2. **Unused modules** (Requisitions, Recruitment, Credentialing): keep in Phase C or defer?
3. **Past-end rule:** auto-complete after how many grace days (proposal: 7)?
4. **Pay/bill rates and stipends:** track now, and who may see them?
5. **Nudges:** email only for now (ACS). Which sender domain should be verified?
6. ~~AI hosting~~ **Decided:** Azure OpenAI GPT-5 in a US region.
7. **Compliance:** retention period for background/medical data; HIPAA scope?
8. ~~Hosting~~ **Decided:** Azure Container Apps + Azure Cache for Redis (see `deployment/azure/main.bicep`).
9. **Migration:** who owns the Supabase project and can provide a full export?
10. ~~Time zone~~ **Decided:** single business zone, `America/New_York` (configurable).
11. **Director emails:** all 9 directors have none on file. Who supplies them?
12. **Status mapping (§6):** does the 5-status + renewal-stage split match how the team actually talks about renewals?
13. **"Active" vs "On Site":** the live app shows 127 Active vs 316 On Site. Confirm that "Active" means *On Site and end date not yet passed*.
