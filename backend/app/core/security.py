"""Authentication building blocks.

How a browser is signed in (both modes):
  * The browser holds ONE cookie: HttpOnly (JavaScript cannot read it), Secure (HTTPS only),
    SameSite=Strict (never sent by other sites). Its value is a short JWT, signed with JWT_SECRET, that carries
    only a random session id. Nothing else about the user, and no Microsoft token, ever reaches the browser.
  * The session id's SHA-256 is stored in user_sessions, so a session can be revoked at once (sign out,
    user deactivated, role changed) and expires after SESSION_IDLE_MINUTES idle / SESSION_MAX_HOURS total.
  * Requests that change data must also send X-CSRF-Token, an HMAC of the session id that the web app keeps
    in memory only. A page on another site can't read it, so it can't forge requests.

Microsoft Entra ID (production) uses the authorization-code flow with PKCE on the SERVER: the API exchanges
the code using its client secret, validates the ID token (signature, issuer, audience, nonce) and then
creates the session above. Local mode (development) checks a PBKDF2 password instead.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
from datetime import timedelta
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt

from app.core.config import get_settings
from app.core.timeutil import now_utc

_ITER = 240_000
SESSION_ISSUER = "sp-tracker"
OIDC_COOKIE_TTL = timedelta(minutes=10)


class AuthError(Exception):
    pass


# ------------------------------------------------------------------ passwords (local mode)
def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return "pbkdf2$%d$%s$%s" % (_ITER, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("pbkdf2$"):
        # Same cost as a real check, so response time doesn't reveal whether the account exists.
        hashlib.pbkdf2_hmac("sha256", password.encode(), b"0" * 16, _ITER)
        return False
    _, it, salt_b64, dk_b64 = stored.split("$")
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(it))
    return hmac.compare_digest(dk, base64.b64decode(dk_b64))


# ------------------------------------------------------------------ session cookie
def cookie_name() -> str:
    # The __Host- prefix makes browsers refuse the cookie unless it is Secure, Path=/ and has no Domain.
    return "__Host-spt_session" if get_settings().secure_cookies else "spt_session"


def new_session_id() -> str:
    return secrets.token_urlsafe(32)


def sid_hash(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()


def encode_session(sid: str, user_id: int, expires_at) -> str:  # noqa: ANN001
    s = get_settings()
    payload = {"sid": sid, "sub": str(user_id), "iss": SESSION_ISSUER, "iat": now_utc(), "exp": expires_at}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def decode_session(token: str) -> dict:
    s = get_settings()
    try:
        return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm], issuer=SESSION_ISSUER,
                          options={"require": ["sid", "sub", "exp", "iat"]})
    except jwt.PyJWTError as exc:
        raise AuthError(str(exc)) from exc


def csrf_token(sid: str) -> str:
    return hmac.new(get_settings().jwt_secret.encode(), f"csrf:{sid}".encode(), hashlib.sha256).hexdigest()


def csrf_ok(sid: str, given: str | None) -> bool:
    return bool(given) and hmac.compare_digest(csrf_token(sid), given or "")


# ------------------------------------------------------------------ Microsoft Entra ID (server-side code flow)
def _authority() -> str:
    return f"https://login.microsoftonline.com/{get_settings().entra_tenant_id}"


def redirect_uri() -> str:
    return get_settings().app_base_url.rstrip("/") + "/api/v1/auth/microsoft/callback"


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def start_entra_login(next_path: str) -> tuple[str, str]:
    """Returns (Microsoft sign-in URL, signed state cookie value). State, nonce and the PKCE verifier live in a
    10-minute signed HttpOnly cookie, never in the page."""
    s = get_settings()
    state, nonce, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = _b64url(hashlib.sha256(verifier.encode()).digest())
    url = f"{_authority()}/oauth2/v2.0/authorize?" + urlencode({
        "client_id": s.entra_client_id, "response_type": "code", "redirect_uri": redirect_uri(),
        "response_mode": "query", "scope": "openid profile email", "state": state, "nonce": nonce,
        "code_challenge": challenge, "code_challenge_method": "S256", "prompt": "select_account"})
    cookie = jwt.encode({"state": state, "nonce": nonce, "pkce": verifier, "next": next_path, "iss": "sp-tracker-oidc",
                         "exp": now_utc() + OIDC_COOKIE_TTL}, s.jwt_secret, algorithm=s.jwt_algorithm)
    return url, cookie


def finish_entra_login(code: str, state: str, cookie: str | None) -> tuple[dict, str]:
    """Validates the callback and returns (ID-token claims, next path)."""
    s = get_settings()
    if not cookie:
        raise AuthError("Sign-in took too long or cookies are blocked. Please try again.")
    try:
        saved = jwt.decode(cookie, s.jwt_secret, algorithms=[s.jwt_algorithm], issuer="sp-tracker-oidc")
    except jwt.PyJWTError as exc:
        raise AuthError("Sign-in took too long. Please try again.") from exc
    if not hmac.compare_digest(saved["state"], state or ""):
        raise AuthError("Sign-in could not be verified. Please try again.")
    r = httpx.post(f"{_authority()}/oauth2/v2.0/token", timeout=15, data={
        "client_id": s.entra_client_id, "client_secret": s.entra_client_secret, "grant_type": "authorization_code",
        "code": code, "redirect_uri": redirect_uri(), "code_verifier": saved["pkce"], "scope": "openid profile email"})
    if r.status_code != 200 or "id_token" not in r.json():
        raise AuthError("Microsoft did not confirm the sign-in. Please try again.")
    claims = validate_id_token(r.json()["id_token"])
    if not hmac.compare_digest(claims.get("nonce", ""), saved["nonce"]):
        raise AuthError("Sign-in could not be verified. Please try again.")
    return claims, saved.get("next") or "/"


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(f"{_authority()}/discovery/v2.0/keys", cache_keys=True)


def validate_id_token(token: str) -> dict:
    s = get_settings()
    try:
        key = _jwks_client().get_signing_key_from_jwt(token).key
        return jwt.decode(token, key, algorithms=["RS256"], audience=s.entra_client_id,
                          issuer=f"{_authority()}/v2.0", options={"require": ["exp", "iat", "oid", "nonce"]})
    except jwt.PyJWTError as exc:
        raise AuthError("Microsoft sign-in token was not valid.") from exc


def entra_logout_url() -> str:
    return f"{_authority()}/oauth2/v2.0/logout?" + urlencode({"post_logout_redirect_uri": get_settings().app_base_url})
