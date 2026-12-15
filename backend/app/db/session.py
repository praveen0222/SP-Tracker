"""Engine/session factory. One codebase, two engines: SQLite (local dev) or Azure SQL (Azure)."""
from __future__ import annotations

import os
import struct
import urllib.parse
from collections.abc import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

SQL_COPT_SS_ACCESS_TOKEN = 1256  # msodbcsql pre-connect attribute for Entra access tokens


def build_url() -> str:
    s = get_settings()
    if s.db_engine == "sqlite":
        os.makedirs(os.path.dirname(os.path.abspath(s.sqlite_path)), exist_ok=True)
        return f"sqlite:///{s.sqlite_path}"
    params = {
        "driver": s.azure_sql_driver,
        "Encrypt": "yes",
        "TrustServerCertificate": "no",
        "Connection Timeout": "30",
    }
    if s.azure_sql_auth == "sql":
        user = urllib.parse.quote_plus(s.azure_sql_user)
        pwd = urllib.parse.quote_plus(s.azure_sql_password)
        cred = f"{user}:{pwd}@"
    else:
        cred = ""  # token injected on connect (managed identity)
    query = urllib.parse.urlencode(params)
    return f"mssql+pyodbc://{cred}{s.azure_sql_server}:1433/{s.azure_sql_database}?{query}"


def _attach_managed_identity(engine: Engine) -> None:
    from azure.identity import DefaultAzureCredential

    s = get_settings()
    credential = DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None)

    @event.listens_for(engine, "do_connect")
    def provide_token(dialect, conn_rec, cargs, cparams):  # noqa: ANN001
        token = credential.get_token("https://database.windows.net/.default").token.encode("utf-16-le")
        cparams["attrs_before"] = {SQL_COPT_SS_ACCESS_TOKEN: struct.pack(f"<I{len(token)}s", len(token), token)}


def create_app_engine(url: str | None = None) -> Engine:
    s = get_settings()
    url = url or build_url()
    if make_url(url).get_backend_name() == "sqlite":
        engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(engine, "connect")
        def sqlite_pragmas(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.close()

        return engine
    # Azure SQL: pre-ping handles serverless auto-pause and dropped connections
    engine = create_engine(url, pool_pre_ping=True, pool_recycle=1800, pool_size=5, max_overflow=10,
                           fast_executemany=True)
    if s.azure_sql_auth == "managed_identity":
        _attach_managed_identity(engine)
    return engine


engine = create_app_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
