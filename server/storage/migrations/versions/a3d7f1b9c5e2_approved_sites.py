"""approved_sites: a user's standing "ask once" answers for web reads

Revision ID: a3d7f1b9c5e2
Revises: b8d0f2a4c6e1
Create Date: 2026-12-25 12:00:00.000000

docs/DECISION_REGISTER.md HARD-AI-4. Additive: no existing table changes;
downgrade drops only this table, after which every site is asked about again.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "a3d7f1b9c5e2"
down_revision: Union[str, Sequence[str], None] = "b8d0f2a4c6e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "approved_sites",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("site", sa.String(length=300), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.user_id"]),
        sa.PrimaryKeyConstraint("user_id", "site"),
    )


def downgrade() -> None:
    op.drop_table("approved_sites")
