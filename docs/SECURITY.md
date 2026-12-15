# Security: how SP Tracker protects sign-in, data and documents

Written for IT, security reviewers and developers. Each item says what is in place and where it lives in the code.

## Sign-in and sessions

| Measure | Detail | Code |
|---|---|---|
| Microsoft single sign-on | Production uses Microsoft Entra ID only (`AUTH_MODE=entra`). The API runs the sign-in on the **server** (authorization code + PKCE, `state` and `nonce` checked) using a client secret kept in Key Vault. The ID token is checked for signature, issuer, audience, expiry and nonce. | `backend/app/core/security.py` |
| No token in the browser | The browser gets one cookie: **HttpOnly** (JavaScript can't read it), **Secure** (HTTPS only, `__Host-` prefix), **SameSite=Strict** (never sent by other sites), no expiry date (gone when the browser closes). It holds a signed JWT carrying only a random session id. Nothing is kept in `localStorage` or `sessionStorage`; `document.cookie` is empty. | `backend/app/services/sessions.py`, `frontend/src/auth.ts` |
| Server-side sessions | Each session is a row in `user_sessions` (only the SHA-256 of the id is stored). Sessions end after `SESSION_IDLE_MINUTES` (60) without activity and `SESSION_MAX_HOURS` (12) at most. Signing out revokes the row at once. | `user_sessions` table |
| Revocation | Deactivating a user, changing their role, e-mail or password signs them out everywhere immediately. | `backend/app/api/v1/admin.py` |
| CSRF protection | Every change (POST/PUT/PATCH/DELETE) must send `X-CSRF-Token`, an HMAC of the session id that the page keeps in memory only. Other sites can't read it, so they can't forge requests. | `backend/app/core/deps.py` |
| Account takeover guard | On first Microsoft sign-in the invited e-mail is bound to the Microsoft account's object id. Another Microsoft account using the same e-mail later is refused. | `resolve_entra_user` |
| Brute force (local dev sign-in) | 10 attempts per 5 minutes per address; an account locks for 15 minutes after 5 wrong passwords; unknown e-mail and wrong password give the same answer in the same time. Passwords are PBKDF2-SHA256, 240,000 rounds. | `backend/app/api/v1/auth.py` |
| No open redirects | After sign-in the app only returns to a path on its own site. | `_safe_next` |
| Production guard | The API refuses to start in production without Entra, a client secret, a 32+ character `JWT_SECRET` and an `https://` address. | `Settings.check_production` |

## What "nothing exposed in DevTools" means here

- **Can't be seen:** the session cookie's value (HttpOnly), any password, Microsoft token, client secret, storage key or connection string. None of these ever reach the browser. `/api/v1/auth/config` returns only the app name, sign-in mode, time zone and two on/off flags.
- **Can be seen, by design:** the data a signed-in person is allowed to see is in the Network tab, because it is on their screen. Roles decide what each person receives (for example, pay and bill rates only for Admin and Finance). The page's JavaScript is public, as on every website, so it contains no secrets. Source maps are not published.
- **Without a session the API returns nothing** except the sign-in settings (401 for everything else).

## Credential documents (view only)

| Measure | Detail |
|---|---|
| Accepted files | PDF, Word (.doc, .docx), Excel (.xls, .xlsx), PNG, JPEG, up to 15 MB. The type is decided from the file's real contents, never its name. |
| Refused files | Macro-enabled files, password-protected/encrypted files, zip bombs, PowerPoint and anything else. |
| No download | There is no download route. The original file never leaves the server. People see page images rendered on the server (PDFium; Word/Excel through LibreOffice), each stamped with the viewer's e-mail and the time. |
| Viewer | Full-screen, no download or print button; right-click, drag, copy, Ctrl+S / Ctrl+P are blocked and printing shows a blank page. Images are fetched through the session and never cached (`no-store`). |
| Honest limit | No website can stop a photo or screenshot of the screen. The watermark shows who took it, and every view is written to the audit log. |
| Storage | Azure Blob Storage, private container, account keys switched off (managed identity only), HTTPS/TLS 1.2, 30-day soft delete. |

## API and web hardening

- Security headers on every response: HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; API answers carry `Content-Security-Policy: default-src 'none'` and `Cache-Control: no-store`.
- Web app CSP: scripts and connections only to its own origin, no plug-ins, no framing, no `<base>` tricks (`deployment/nginx.conf`).
- The API documentation pages are switched off in production; nginx and uvicorn don't reveal their versions.
- Every input is validated (Pydantic, `extra="forbid"`); AI output and e-mail previews are sanitised; e-mail previews show in a sandboxed frame.
- Every change is written to the audit log, including sign-in, sign-out, lockouts and document views.
- Secrets live in Key Vault and reach the containers as secret references; databases, storage and OpenAI use the managed identity, not passwords.

## For a penetration test or review

Run the automated checks: `cd backend; python -m pytest tests/test_security.py -v`. They cover the cookie flags, CSRF, idle expiry, revocation, lockout, rate limiting, the Microsoft callback, view-only documents, and refused file types.
