"""E-mail delivery.

Every e-mail is first stored as a Notification row, then delivered by the `send_notification` task.

- EMAIL_ENABLED=false (default): nothing leaves the system; the row is marked "suppressed".
- EMAIL_PROVIDER=console: logged only (local development).
- EMAIL_PROVIDER=acs: Azure Communication Services.
- EMAIL_PROVIDER=graph: a Microsoft 365 mailbox (EMAIL_SENDER) through Microsoft Graph sendMail, signed in with
  GRAPH_TENANT_ID / GRAPH_CLIENT_ID / GRAPH_CLIENT_SECRET (or the managed identity when the secret is empty).
- EMAIL_REDIRECT_TO: testing safety net, every e-mail goes to that address instead of the real recipients.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote

import httpx
from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutil import now_utc
from app.models import Notification

log = logging.getLogger("email")
templates = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / "templates"),
                        autoescape=select_autoescape(["html"]))

GRAPH_SCOPE = "https://graph.microsoft.com/.default"
DISABLED_REASON = "E-mail is switched off for this environment (EMAIL_ENABLED=false). Saved, not sent."


class EmailError(RuntimeError):
    pass


@lru_cache
def _acs_client():  # noqa: ANN202
    from azure.communication.email import EmailClient

    s = get_settings()
    if s.acs_connection_string:
        return EmailClient.from_connection_string(s.acs_connection_string)
    from azure.identity import DefaultAzureCredential

    return EmailClient(s.acs_endpoint, DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None))


@lru_cache
def _graph_credential():  # noqa: ANN202
    s = get_settings()
    if s.graph_client_secret:
        from azure.identity import ClientSecretCredential

        return ClientSecretCredential(s.graph_tenant_id, s.graph_client_id, s.graph_client_secret)
    from azure.identity import DefaultAzureCredential

    return DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None)


def _send_graph(to: list[str], subject: str, html: str) -> None:
    s = get_settings()
    token = _graph_credential().get_token(GRAPH_SCOPE).token
    payload = {
        "message": {
            "subject": subject,
            "body": {"contentType": "HTML", "content": html},
            "toRecipients": [{"emailAddress": {"address": a}} for a in to],
        },
        "saveToSentItems": True,
    }
    url = f"https://graph.microsoft.com/v1.0/users/{quote(s.email_sender)}/sendMail"
    r = httpx.post(url, json=payload, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    if r.status_code != 202:
        try:
            detail = r.json().get("error", {}).get("message", "")
        except ValueError:
            detail = r.text[:300]
        raise EmailError(f"Microsoft Graph refused the e-mail ({r.status_code}): {detail}")


def _send_acs(to: list[str], subject: str, html: str) -> None:
    s = get_settings()
    message = {"senderAddress": s.email_sender,
               "recipients": {"to": [{"address": a} for a in to]},
               "content": {"subject": subject, "html": html}}
    _acs_client().begin_send(message).result()


def deliver(to: list[str], subject: str, html: str) -> None:
    s = get_settings()
    if s.email_redirect_to:
        subject = f"[TEST, meant for {', '.join(to)}] {subject}"
        to = [a.strip() for a in s.email_redirect_to.split(",") if a.strip()]
    if s.email_provider == "console":
        log.info("EMAIL (console) to=%s subject=%s bytes=%d", to, subject, len(html))
    elif s.email_provider == "graph":
        _send_graph(to, subject, html)
    else:
        _send_acs(to, subject, html)


def queue_email(db: Session, *, to: list[str], subject: str, html: str, kind: str, related_type: str | None = None,
                related_id: int | None = None, created_by_id: int | None = None) -> Notification:
    n = Notification(channel="email", to=",".join(sorted(set(to))), subject=subject, body_html=html, kind=kind,
                     related_type=related_type, related_id=related_id, created_by_id=created_by_id)
    db.add(n)
    db.flush()
    return n


def send_now(db: Session, n: Notification) -> Notification:
    if not get_settings().email_enabled:
        n.status, n.error = "suppressed", DISABLED_REASON
        log.info("EMAIL suppressed (EMAIL_ENABLED=false) to=%s subject=%s", n.to, n.subject)
        db.commit()
        return n
    try:
        deliver(n.to.split(","), n.subject, n.body_html)
        n.status, n.sent_at, n.error = "sent", now_utc(), None
    except Exception as exc:  # noqa: BLE001 - recorded and surfaced in Admin
        n.status, n.error = "failed", str(exc)[:1000]
    db.commit()
    return n


def status() -> dict:
    """What the Admin screens show about outgoing e-mail (no secrets)."""
    s = get_settings()
    return {"email_enabled": s.email_enabled, "email_provider": s.email_provider, "email_sender": s.email_sender,
            "email_redirect_to": s.email_redirect_to or None}


def render(template: str, **ctx) -> str:  # noqa: ANN003
    s = get_settings()
    return templates.get_template(template).render(app_name=s.app_name, base_url=s.app_base_url, **ctx)
