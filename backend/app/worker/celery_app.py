"""Celery: two scheduled jobs only.
  - daily_maintenance (00:30 local): roll statuses + refresh alerts (contracts, credentials, competency)
  - notifier_tick (hourly at :05): sends the combined report when it is enabled and due
On-demand tasks: send_notification (e-mail delivery), extract_document (AI reading of an upload)."""
from __future__ import annotations

import ssl

from celery import Celery
from celery.schedules import crontab

from app.core.config import get_settings

s = get_settings()
celery = Celery("sp_tracker", broker=s.redis_url, backend=s.redis_url, include=["app.worker.tasks"])
celery.conf.update(
    timezone=s.app_timezone,
    enable_utc=True,
    task_always_eager=s.celery_always_eager,
    task_eager_propagates=False,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    result_expires=3600,
    # Azure Cache for Redis uses TLS (rediss://, port 6380)
    **({"broker_use_ssl": {"ssl_cert_reqs": ssl.CERT_REQUIRED},
        "redis_backend_use_ssl": {"ssl_cert_reqs": ssl.CERT_REQUIRED}} if s.redis_url.startswith("rediss://") else {}),
    beat_schedule={
        "daily-maintenance": {"task": "app.worker.tasks.daily_maintenance", "schedule": crontab(hour=0, minute=30)},
        "notifier-tick": {"task": "app.worker.tasks.notifier_tick", "schedule": crontab(minute=5)},
    },
)
