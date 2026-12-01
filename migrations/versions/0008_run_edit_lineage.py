"""run edit lineage: track runs derived from manual edits of another run

Revision ID: 0008_run_edit_lineage
Revises: 0007_run_publish
Create Date: 2026-12-01
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008_run_edit_lineage"
down_revision: str | Sequence[str] | None = "0007_run_publish"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "timetable_runs",
        sa.Column("source_run_id", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "timetable_runs",
        sa.Column("is_edited", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_timetable_runs_source_run_id", "timetable_runs", ["source_run_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_timetable_runs_source_run_id", table_name="timetable_runs")
    op.drop_column("timetable_runs", "is_edited")
    op.drop_column("timetable_runs", "source_run_id")
