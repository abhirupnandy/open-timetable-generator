"""run lifecycle: pid and cancellation for out-of-process solves

Revision ID: 0006_run_lifecycle
Revises: 0005_users
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_run_lifecycle"
down_revision: str | Sequence[str] | None = "0005_users"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("timetable_runs", sa.Column("pid", sa.Integer(), nullable=True))
    op.add_column(
        "timetable_runs",
        sa.Column(
            "cancel_requested", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("timetable_runs", "cancel_requested")
    op.drop_column("timetable_runs", "pid")
