from __future__ import annotations

import logging

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1 import accounts, admin, auth, chat, documents, operations
from app.core.config import get_settings
from app.db.session import engine
from app.domain.errors import DomainError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()
settings.check_production()

app = FastAPI(title=f"{settings.app_name} API", version="1.0.0",
              docs_url="/api/docs" if settings.environment != "prod" else None,
              openapi_url="/api/openapi.json" if settings.environment != "prod" else None)

app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_credentials=True,
                   allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"], allow_headers=["Content-Type", "X-CSRF-Token"])


@app.middleware("http")
async def security_headers(request: Request, call_next):  # noqa: ANN001, ANN201
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=(), usb=()")
    resp.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        # API answers are data, never pages: nothing in them may run or be framed, and nothing is cached.
        resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
        if "cache-control" not in resp.headers:
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Pragma"] = "no-cache"
    return resp


@app.exception_handler(DomainError)
async def domain_error(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse({"error": exc.code, "message": exc.message}, status_code=exc.status)


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    fields = [{"field": ".".join(str(p) for p in e["loc"][1:]) or "body",
               "message": str(e["msg"]).removeprefix("Value error, ")} for e in exc.errors()]
    return JSONResponse({"error": "validation", "message": fields[0]["message"] if fields else "Invalid input",
                         "fields": fields}, status_code=422)


api = APIRouter(prefix="/api/v1")
for r in (auth.router, operations.router, accounts.router, documents.router, admin.router, chat.router):
    api.include_router(r)
app.include_router(api)


@app.get("/healthz", include_in_schema=False)
def healthz() -> dict:
    return {"ok": True}


@app.get("/readyz", include_in_schema=False)
def readyz() -> JSONResponse:
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return JSONResponse({"ok": True, "db": settings.db_engine})
    except Exception:  # noqa: BLE001
        return JSONResponse({"ok": False}, status_code=503)
