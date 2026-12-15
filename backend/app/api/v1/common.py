from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

MAX_PAGE = 200


def page(db: Session, q, limit: int, offset: int, fn) -> dict[str, Any]:  # noqa: ANN001
    """Count + slice a select(). `fn` serialises each row."""
    limit = max(1, min(limit, MAX_PAGE))
    total = db.scalar(select(func.count()).select_from(q.order_by(None).subquery())) or 0
    rows = db.scalars(q.limit(limit).offset(max(offset, 0))).unique().all()
    return {"total": total, "limit": limit, "offset": offset, "items": [fn(r) for r in rows]}


def like(v: str) -> str:
    return "%" + v.lower().replace("%", "").replace("_", "") + "%"
