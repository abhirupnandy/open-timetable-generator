"""Enforce one published timetable across API processes."""

import sqlalchemy as sa
from alembic import op

revision = "0012_single_published_run"
down_revision = "0011_single_active_run"

INDEX_NAME = "uq_timetable_runs_published"
PUBLISHED = sa.text("published")


def upgrade() -> None:
    runs = sa.table(
        "timetable_runs",
        sa.column("id"),
        sa.column("published", sa.Boolean()),
        sa.column("started_at"),
    )
    latest = (
        sa.select(runs.c.id)
        .where(runs.c.published)
        .order_by(runs.c.started_at.desc(), runs.c.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    op.execute(runs.update().where(runs.c.published, runs.c.id != latest).values(published=False))
    op.create_index(
        INDEX_NAME,
        "timetable_runs",
        ["published"],
        unique=True,
        sqlite_where=PUBLISHED,
        postgresql_where=PUBLISHED,
    )


def downgrade() -> None:
    op.drop_index(INDEX_NAME, table_name="timetable_runs")
