"""Outgoing e-mail: master switch, test redirect and the Microsoft 365 (Graph) mailbox provider."""
from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.models import Notification
from app.services import email


@pytest.fixture()
def note(db):
    n = email.queue_email(db, to=["poc@hospital.example", "director@example.com"], subject="Renewal: test",
                          html="<p>Hello</p>", kind="renewal")
    db.commit()
    return n


def test_switched_off_by_default_saves_but_does_not_send(db, note, monkeypatch):
    sent = []
    monkeypatch.setattr(email, "deliver", lambda *a: sent.append(a))
    assert get_settings().email_enabled is False
    n = email.send_now(db, note)
    assert n.status == "suppressed" and "EMAIL_ENABLED=false" in n.error
    assert sent == []
    assert db.get(Notification, n.id).sent_at is None


def test_redirect_sends_everything_to_the_test_address(db, note, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "email_enabled", True)
    monkeypatch.setattr(s, "email_redirect_to", "qa@example.com")
    calls = []
    monkeypatch.setattr(s, "email_provider", "graph")
    monkeypatch.setattr(email, "_send_graph", lambda to, subject, html: calls.append((to, subject)))
    assert email.send_now(db, note).status == "sent"
    to, subject = calls[0]
    assert to == ["qa@example.com"]
    assert subject.startswith("[TEST, meant for director@example.com, poc@hospital.example]")


class _Resp:
    def __init__(self, code: int, body: dict | None = None):
        self.status_code, self._body, self.text = code, body or {}, ""

    def json(self) -> dict:
        return self._body


class _Cred:
    def get_token(self, scope: str):  # noqa: ANN201
        assert scope == "https://graph.microsoft.com/.default"
        return type("T", (), {"token": "tkn"})()


def test_graph_provider_posts_sendmail_from_the_mailbox(db, note, monkeypatch):
    s = get_settings()
    for k, v in {"email_enabled": True, "email_provider": "graph", "email_sender": "sp-tracker@steris.example",
                 "graph_tenant_id": "t", "graph_client_id": "c", "graph_client_secret": "x"}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(email, "_graph_credential", lambda: _Cred())
    seen = {}

    def fake_post(url, json, headers, timeout):  # noqa: ANN001, ANN202, A002
        seen.update(url=url, json=json, headers=headers)
        return _Resp(202)

    monkeypatch.setattr(email.httpx, "post", fake_post)
    assert email.send_now(db, note).status == "sent"
    assert seen["url"] == "https://graph.microsoft.com/v1.0/users/sp-tracker%40steris.example/sendMail"
    assert seen["headers"]["Authorization"] == "Bearer tkn"
    msg = seen["json"]["message"]
    assert msg["body"]["contentType"] == "HTML"
    assert sorted(r["emailAddress"]["address"] for r in msg["toRecipients"]) == ["director@example.com",
                                                                                  "poc@hospital.example"]


def test_graph_error_is_recorded_as_failed(db, note, monkeypatch):
    s = get_settings()
    for k, v in {"email_enabled": True, "email_provider": "graph", "email_sender": "box@steris.example"}.items():
        monkeypatch.setattr(s, k, v)
    monkeypatch.setattr(email, "_graph_credential", lambda: _Cred())
    monkeypatch.setattr(email.httpx, "post",
                        lambda *a, **k: _Resp(403, {"error": {"message": "Access is denied."}}))
    n = email.send_now(db, note)
    assert n.status == "failed" and "403" in n.error and "Access is denied" in n.error


def test_production_refuses_graph_without_app_registration(monkeypatch):
    s = get_settings()
    for k, v in {"environment": "prod", "auth_mode": "entra", "celery_always_eager": False,
                 "storage_backend": "azure_blob", "db_engine": "azuresql", "email_enabled": True,
                 "email_provider": "graph", "graph_tenant_id": "", "graph_client_id": ""}.items():
        monkeypatch.setattr(s, k, v)
    with pytest.raises(RuntimeError, match="GRAPH_TENANT_ID"):
        s.check_production()


def test_admin_notifier_shows_email_status(client, admin):
    env = client.get("/api/v1/admin/notifier", headers=admin).json()["env"]
    assert env["email_enabled"] is False and env["email_provider"] == "console"
    assert "graph_client_secret" not in env
    assert client.get("/api/v1/auth/config").json()["email_enabled"] is False
