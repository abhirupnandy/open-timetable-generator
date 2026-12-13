"""Distinguish Symfony-supervised jobs from legacy workers during cutover."""

import sqlalchemy as sa
from alembic import op

revision = "0019_run_executor"
down_revision = "0018_school_cleanup"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "timetable_runs",
        sa.Column("executor", sa.String(12), nullable=False, server_default="django"),
    )


def downgrade() -> None:
    op.drop_column("timetable_runs", "executor")
