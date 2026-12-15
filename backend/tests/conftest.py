"""Test setup: a fresh SQLite database seeded with fictional sample data, local auth, eager Celery,
console e-mail, and a scripted fake model instead of Azure OpenAI."""
from __future__ import annotations

import os
import tempfile

_tmp = tempfile.mkdtemp(prefix="sp-tracker-tests-")
os.environ.update({
    "ENVIRONMENT": "test", "DB_ENGINE": "sqlite", "SQLITE_PATH": os.path.join(_tmp, "test.db"),
    "AUTH_MODE": "local", "JWT_SECRET": "test-secret-test-secret-test-secret-1234", "CELERY_ALWAYS_EAGER": "true",
    "EMAIL_PROVIDER": "console", "STORAGE_BACKEND": "local", "LOCAL_STORAGE_DIR": os.path.join(_tmp, "files"),
    "NOTIFIER_ENABLED": "false", "NOTIFIER_AUTO_SEND": "false", "AZURE_OPENAI_ENDPOINT": "",
    "CONTENT_SAFETY_ENDPOINT": "", "SEED_ADMIN_EMAIL": "admin@example.com", "SEED_ADMIN_PASSWORD": "ChangeMe!123",
    "AI_RATE_LIMIT_PER_MINUTE": "1000",
})

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import seed  # noqa: E402
from app.ai.client import LLMResult, ToolCall, set_llm  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database():
    seed.migrate()
    db = SessionLocal()
    seed.seed_reference(db)
    seed.seed_sample(db)
    db.close()
    yield


@pytest.fixture()
def db():
    s = SessionLocal()
    yield s
    s.close()


@pytest.fixture(scope="session")
def client():
    return TestClient(app)


def _login(client: TestClient, email: str) -> dict:
    """Signs in and returns the headers a browser would send: the session cookie and the CSRF token.
    The shared client's cookie jar is cleared so each test chooses its user explicitly."""
    from app.api.v1.auth import login_limiter

    login_limiter.hits.clear()  # every test signs in from the same address
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "ChangeMe!123"})
    assert r.status_code == 200, r.text
    cookie = r.cookies.get("spt_session")
    assert cookie and "access_token" not in r.json()
    client.cookies.clear()
    return {"Cookie": f"spt_session={cookie}", "X-CSRF-Token": r.json()["csrf_token"]}


def make_pdf(pages: int = 1) -> bytes:
    """A real (blank) PDF, built with PDFium."""
    import io

    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(612, 792)
    out = io.BytesIO()
    doc.save(out)
    doc.close()
    return out.getvalue()


@pytest.fixture(scope="session")
def admin(client):
    return _login(client, "admin@example.com")


@pytest.fixture(scope="session")
def recruiter(client):
    return _login(client, "recruiter@example.com")


@pytest.fixture(scope="session")
def viewer(client):
    return _login(client, "viewer@example.com")


class FakeLLM:
    """Replays a script of responses; records the messages it was sent."""

    def __init__(self, script: list[LLMResult]):
        self.script = list(script)
        self.calls: list[list[dict]] = []

    def chat(self, messages, tools=None, response_format=None, deployment=None):  # noqa: ANN001
        self.calls.append(messages)
        return self.script.pop(0) if self.script else LLMResult(content="<p>Done.</p>", model="fake")


@pytest.fixture()
def fake_llm():
    def install(*script: LLMResult) -> FakeLLM:
        f = FakeLLM(list(script))
        set_llm(f)
        return f

    yield install
    set_llm(None)


def call(name: str, args: str, cid: str = "c1") -> LLMResult:
    return LLMResult(tool_calls=[ToolCall(id=cid, name=name, arguments=args)], model="fake")
