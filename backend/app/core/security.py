"""Authentication: Microsoft Entra ID bearer tokens in Azure, signed local tokens for development."""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
from datetime import timedelta
from functools import lru_cache

import jwt

from app.core.config import get_settings
from app.core.timeutil import now_utc

_ITER = 240_000


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITER)
    return "pbkdf2$%d$%s$%s" % (_ITER, base64.b64encode(salt).decode(), base64.b64encode(dk).decode())


def verify_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("pbkdf2$"):
        return False
    _, it, salt_b64, dk_b64 = stored.split("$")
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b64), int(it))
    return hmac.compare_digest(dk, base64.b64decode(dk_b64))


def create_local_token(user_id: int, email: str) -> str:
    s = get_settings()
    payload = {"sub": str(user_id), "email": email, "iss": "sp-tracker-local",
               "iat": now_utc(), "exp": now_utc() + timedelta(minutes=s.jwt_ttl_minutes)}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


@lru_cache
def _jwks_client() -> jwt.PyJWKClient:
    tenant = get_settings().entra_tenant_id
    return jwt.PyJWKClient(f"https://login.microsoftonline.com/{tenant}/discovery/v2.0/keys", cache_keys=True)


class AuthError(Exception):
    pass


def decode_token(token: str) -> dict:
    """Returns claims. Local mode: {'sub','email'}; Entra mode: {'oid','email'/'preferred_username', ...}."""
    s = get_settings()
    try:
        if s.auth_mode == "local":
            return jwt.decode(token, s.jwt_secret, algorithms=[s.jwt_algorithm], issuer="sp-tracker-local")
        key = _jwks_client().get_signing_key_from_jwt(token).key
        audiences = [s.entra_api_client_id, f"api://{s.entra_api_client_id}"]
        return jwt.decode(token, key, algorithms=["RS256"], audience=audiences,
                          issuer=f"https://login.microsoftonline.com/{s.entra_tenant_id}/v2.0")
    except jwt.PyJWTError as exc:
        raise AuthError(str(exc)) from exc
