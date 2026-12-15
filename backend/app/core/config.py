"""Application settings, read from environment variables / .env (see deployment/.env.example)."""
from __future__ import annotations

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=(".env", "../deployment/.env"), extra="ignore")

    # --- app ---
    app_name: str = "SP Traveler Tracker"
    environment: Literal["local", "dev", "test", "prod"] = "local"
    app_timezone: str = "America/New_York"  # US region; all "today" logic uses this zone
    app_base_url: str = "http://localhost:5173"  # used for links in emails
    cors_origins: str = "http://localhost:5173"
    log_level: str = "INFO"

    # --- database ---
    db_engine: Literal["sqlite", "azuresql"] = "sqlite"
    sqlite_path: str = "./data/tracker.db"
    azure_sql_server: str = ""  # e.g. sptracker-sql.database.windows.net
    azure_sql_database: str = "sptracker"
    azure_sql_auth: Literal["sql", "managed_identity"] = "managed_identity"
    azure_sql_user: str = ""
    azure_sql_password: str = ""
    azure_sql_driver: str = "ODBC Driver 18 for SQL Server"
    azure_client_id: str = ""  # user-assigned managed identity client id (optional)

    # --- auth ---
    auth_mode: Literal["entra", "local"] = "local"
    entra_tenant_id: str = ""
    entra_client_id: str = ""  # the app registration (platform "Web") that signs users in
    entra_client_secret: str = ""  # its client secret; the browser never sees it or any Microsoft token
    # Sessions: the browser gets only an HttpOnly, Secure, SameSite=Strict cookie holding a signed JWT.
    jwt_secret: str = "change-me-local-only"  # signs the session JWT; 32+ random characters in production
    session_idle_minutes: int = 60  # signed out after this long without activity
    session_max_hours: int = 12  # signed out after this long, active or not
    login_max_failures: int = 5  # local sign-in: lock the account after this many wrong passwords
    login_lock_minutes: int = 15

    # --- storage (credential documents) ---
    storage_backend: Literal["local", "azure_blob"] = "local"
    local_storage_dir: str = "./data/uploads"
    azure_storage_account_url: str = ""  # https://<account>.blob.core.windows.net
    azure_storage_connection_string: str = ""  # optional; managed identity used when empty
    azure_storage_container: str = "credential-documents"
    max_upload_mb: int = 15
    # LibreOffice "soffice" turns Word/Excel files into page images for the viewer. Found on PATH when empty
    # (installed in the Docker image). Without it, Word/Excel previews fall back to a simple HTML view.
    office_converter_path: str = ""

    # --- email ---
    email_enabled: bool = False  # master switch: when false every e-mail is saved as "suppressed", nothing is sent
    email_provider: Literal["console", "acs", "graph"] = "console"
    email_sender: str = "DoNotReply@example.com"  # ACS sender address, or the Microsoft 365 mailbox for graph
    email_redirect_to: str = ""  # testing: send every e-mail to this address instead of the real recipients
    acs_connection_string: str = ""
    acs_endpoint: str = ""  # managed identity alternative: https://<name>.communication.azure.com
    graph_tenant_id: str = ""  # Microsoft 365 tenant of the mailbox (graph provider)
    graph_client_id: str = ""  # app registration with the Mail.Send application permission
    graph_client_secret: str = ""  # empty -> managed identity (needs Mail.Send granted to the identity)

    # --- notifier (combined report email) ---
    notifier_enabled: bool = False  # master switch: no report email leaves the system when false
    notifier_auto_send: bool = False  # scheduled sending; manual "send now" still needs notifier_enabled

    # --- background jobs ---
    redis_url: str = "redis://localhost:6379/0"
    celery_always_eager: bool = True  # run tasks inline when no worker (local dev / tests)

    # --- AI: Azure OpenAI (GPT-5) ---
    ai_enabled: bool = True
    azure_openai_endpoint: str = ""  # https://<resource>.openai.azure.com
    azure_openai_api_key: str = ""  # empty -> managed identity / Entra token
    azure_openai_api_version: str = "2025-04-01-preview"
    azure_openai_deployment: str = "gpt-5"  # deployment name of the GPT-5 model
    azure_openai_extraction_deployment: str = ""  # optional separate deployment for document reading
    ai_reasoning_effort: Literal["minimal", "low", "medium", "high"] = "low"
    ai_max_tool_rounds: int = 6
    ai_max_input_chars: int = 4000
    ai_rate_limit_per_minute: int = 20

    # --- AI safety ---
    content_safety_endpoint: str = ""  # Azure AI Content Safety (Prompt Shields), optional
    content_safety_key: str = ""
    injection_block_threshold: int = 5

    # --- MCP server ---
    mcp_api_keys: str = ""  # comma list "key:user@email" pairs for MCP clients
    pending_action_ttl_minutes: int = 30

    # --- seed ---
    seed_admin_email: str = "admin@example.com"
    seed_admin_password: str = "ChangeMe!123"

    jwt_algorithm: str = Field(default="HS256")

    @property
    def cors_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def secure_cookies(self) -> bool:
        return self.environment not in ("local", "test")

    @property
    def ai_configured(self) -> bool:
        return self.ai_enabled and bool(self.azure_openai_endpoint)


    def check_production(self) -> None:
        """Refuses unsafe settings in production (called at API start-up)."""
        if self.environment != "prod":
            return
        problems = []
        if self.auth_mode != "entra":
            problems.append("AUTH_MODE must be 'entra' in production")
        if not (self.entra_tenant_id and self.entra_client_id and self.entra_client_secret):
            problems.append("ENTRA_TENANT_ID, ENTRA_CLIENT_ID and ENTRA_CLIENT_SECRET are required in production")
        if len(self.jwt_secret) < 32 or "change-me" in self.jwt_secret:
            problems.append("JWT_SECRET must be a random value of 32+ characters in production")
        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL must be https:// in production")
        if self.celery_always_eager:
            problems.append("CELERY_ALWAYS_EAGER must be false in production (use the worker)")
        if self.storage_backend != "azure_blob":
            problems.append("STORAGE_BACKEND must be 'azure_blob' in production")
        if self.db_engine != "azuresql":
            problems.append("DB_ENGINE must be 'azuresql' in production")
        if self.email_enabled and self.email_provider == "console":
            problems.append("EMAIL_PROVIDER must be 'acs' or 'graph' when EMAIL_ENABLED is true in production")
        if self.email_enabled and self.email_provider == "graph" and not (self.graph_tenant_id and self.graph_client_id):
            problems.append("GRAPH_TENANT_ID and GRAPH_CLIENT_ID are required for the graph e-mail provider")
        if problems:
            raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


@lru_cache
def get_settings() -> Settings:
    return Settings()
