"""automation: a fencing token on each n8n idempotency record

Revision ID: b8d0f2a4c6e1
Revises: f9a1c3e5b7d2
Create Date: 2026-11-28 12:00:00.000000

docs/32 §4. `automation_invocations` let a stale `reserved` row be re-taken by
a new attempt, but the original attempt's later writes were unconditional: if
it stalled past `stale_after` and then resumed, it could still mark the key
`in_progress` and send, so two attempts could both send. `holder` is a random
token set on every (re-)reservation; every later write must match it.

Additive: one nullable column. Rows written before this revision keep NULL;
their holders were processes the upgrade's restart ended, so no live attempt
can match them, and a stale one is re-taken (with a token) as before.
Downgrade drops only this column.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "b8d0f2a4c6e1"
down_revision: Union[str, Sequence[str], None] = "f9a1c3e5b7d2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("automation_invocations", sa.Column("holder", sa.String(length=32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("automation_invocations") as batch:
        batch.drop_column("holder")
