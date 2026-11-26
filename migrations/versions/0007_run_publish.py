"""run publish state: only the published run is visible to faculty

Revision ID: 0007_run_publish
Revises: 0006_run_lifecycle
Create Date: 2026-11-26
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_run_publish"
down_revision: str | Sequence[str] | None = "0006_run_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "timetable_runs",
        sa.Column("published", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_timetable_runs_published", "timetable_runs", ["published"]
    )


def downgrade() -> None:
    op.drop_index("ix_timetable_runs_published", table_name="timetable_runs")
    op.drop_column("timetable_runs", "published")
