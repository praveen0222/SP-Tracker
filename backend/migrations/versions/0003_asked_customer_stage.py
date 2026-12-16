"""renewal stage 'Asked customer' -> 'Asked Customer' (STERIS style: Customer always has a capital C)

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16 10:00:00
"""
from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

STAGES = "('Due','{asked}','Customer approved','Tech signed','Customer declined')"


def _swap(old: str, new: str) -> None:
    # Drop the old check first: the new value is not allowed by it.
    with op.batch_alter_table("placements") as b:
        b.drop_constraint("ck_renewal_stage", type_="check")
    op.execute(f"UPDATE placements SET renewal_stage = '{new}' WHERE renewal_stage = '{old}'")
    op.execute(f"UPDATE placement_history SET from_stage = '{new}' WHERE from_stage = '{old}'")
    op.execute(f"UPDATE placement_history SET to_stage = '{new}' WHERE to_stage = '{old}'")
    with op.batch_alter_table("placements") as b:
        b.create_check_constraint("ck_renewal_stage", "renewal_stage IS NULL OR renewal_stage IN " + STAGES.format(asked=new))


def upgrade() -> None:
    _swap("Asked customer", "Asked Customer")


def downgrade() -> None:
    _swap("Asked Customer", "Asked customer")
