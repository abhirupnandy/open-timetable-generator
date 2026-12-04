"""Enforce one running timetable across API processes."""

from alembic import op
from sqlalchemy import text

revision = "0011_single_active_run"
down_revision = "0010_room_allocations"

INDEX_NAME = "uq_timetable_runs_running"
RUNNING = text("status = 'running'")


def upgrade() -> None:
    op.create_index(
        INDEX_NAME,
        "timetable_runs",
        ["status"],
        unique=True,
        sqlite_where=RUNNING,
        postgresql_where=RUNNING,
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="timetable_runs")
