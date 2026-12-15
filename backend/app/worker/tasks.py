from __future__ import annotations

import logging
from collections.abc import Callable

from app.core.rbac import SYSTEM, Actor
from app.core.timeutil import now_utc
from app.db.session import SessionLocal
from app.models import JobRun, Notification
from app.worker.celery_app import celery

log = logging.getLogger("jobs")


def _run(job: str, trigger: str, fn: Callable) -> dict:  # noqa: ANN001
    """Records every scheduled/manual job in job_runs so Admin → Jobs shows what happened."""
    db = SessionLocal()
    run = JobRun(job=job, trigger=trigger)
    db.add(run)
    db.commit()
    try:
        result = fn(db) or {}
        run.status = "skipped" if result.get("skipped") else "ok"
        run.result = result
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        log.exception("job %s failed", job)
        run.status, run.result = "failed", {"error": str(exc)[:500]}
    run.finished_at = now_utc()
    db.add(run)
    db.commit()
    out = run.result or {}
    db.close()
    return out


@celery.task(name="app.worker.tasks.daily_maintenance")
def daily_maintenance(trigger: str = "schedule") -> dict:
    from app.domain.alerts import refresh_alerts
    from app.domain.ops import roll_statuses
    from app.services.sessions import purge

    return _run("daily_maintenance", trigger,
                lambda db: {"statuses": roll_statuses(db, SYSTEM), "alerts": refresh_alerts(db),
                            "old_sessions_removed": purge(db)})


@celery.task(name="app.worker.tasks.notifier_tick")
def notifier_tick(trigger: str = "schedule") -> dict:
    from app.services.notifier import due_now, send_report

    def go(db):  # noqa: ANN001, ANN202
        if trigger == "schedule" and not due_now(db):
            return {"skipped": True}
        return send_report(db, Actor(user=None, channel="system"), trigger="scheduled")

    if trigger == "schedule":  # avoid a job_runs row every hour when nothing is due
        db = SessionLocal()
        try:
            if not due_now(db):
                return {"skipped": True}
        finally:
            db.close()
    return _run("notifier_report", trigger, go)


@celery.task(name="app.worker.tasks.send_notification", autoretry_for=(ConnectionError,), retry_backoff=True,
             max_retries=5)
def send_notification(notification_id: int) -> str:
    from app.services.email import send_now

    db = SessionLocal()
    try:
        n = db.get(Notification, notification_id)
        if n is None or n.status == "sent":
            return "skip"
        return send_now(db, n).status
    finally:
        db.close()


@celery.task(name="app.worker.tasks.extract_document")
def extract_document(document_id: int, user_id: int | None = None) -> str:
    from app.ai.extraction import run_extraction

    db = SessionLocal()
    try:
        return run_extraction(db, document_id, user_id)
    finally:
        db.close()


JOBS = {"daily_maintenance": daily_maintenance, "notifier_report": notifier_tick}
_ = SYSTEM
