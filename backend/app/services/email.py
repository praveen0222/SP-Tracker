"""E-mail delivery: Azure Communication Services in Azure, console log locally.
Every e-mail is first stored as a Notification row, then delivered by the `send_notification` task."""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.timeutil import now_utc
from app.models import Notification

log = logging.getLogger("email")
templates = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / "templates"),
                        autoescape=select_autoescape(["html"]))


@lru_cache
def _acs_client():  # noqa: ANN202
    from azure.communication.email import EmailClient

    s = get_settings()
    if s.acs_connection_string:
        return EmailClient.from_connection_string(s.acs_connection_string)
    from azure.identity import DefaultAzureCredential

    return EmailClient(s.acs_endpoint, DefaultAzureCredential(managed_identity_client_id=s.azure_client_id or None))


def deliver(to: list[str], subject: str, html: str) -> None:
    s = get_settings()
    if s.email_provider == "console":
        log.info("EMAIL (console) to=%s subject=%s bytes=%d", to, subject, len(html))
        return
    message = {"senderAddress": s.email_sender,
               "recipients": {"to": [{"address": a} for a in to]},
               "content": {"subject": subject, "html": html}}
    _acs_client().begin_send(message).result()


def queue_email(db: Session, *, to: list[str], subject: str, html: str, kind: str, related_type: str | None = None,
                related_id: int | None = None, created_by_id: int | None = None) -> Notification:
    n = Notification(channel="email", to=",".join(sorted(set(to))), subject=subject, body_html=html, kind=kind,
                     related_type=related_type, related_id=related_id, created_by_id=created_by_id)
    db.add(n)
    db.flush()
    return n


def send_now(db: Session, n: Notification) -> Notification:
    try:
        deliver(n.to.split(","), n.subject, n.body_html)
        n.status, n.sent_at, n.error = "sent", now_utc(), None
    except Exception as exc:  # noqa: BLE001 - recorded and surfaced in Admin
        n.status, n.error = "failed", str(exc)[:1000]
    db.commit()
    return n


def render(template: str, **ctx) -> str:  # noqa: ANN003
    s = get_settings()
    return templates.get_template(template).render(app_name=s.app_name, base_url=s.app_base_url, **ctx)
