"""Align the database JSON columns with Django's PostgreSQL JSONField."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0016_postgres_json_fields"
down_revision = "0015_student_profiles"


def upgrade() -> None:
    op.alter_column(
        "faculty", "allowed_days", type_=JSONB(), postgresql_using="allowed_days::jsonb"
    )
    op.alter_column(
        "timetable_runs", "result_json", type_=JSONB(), postgresql_using="result_json::jsonb"
    )
    op.alter_column(
        "timetable_runs", "files_json", type_=JSONB(), postgresql_using="files_json::jsonb"
    )


def downgrade() -> None:
    op.alter_column(
        "faculty", "allowed_days", type_=sa.JSON(), postgresql_using="allowed_days::json"
    )
    op.alter_column(
        "timetable_runs", "result_json", type_=sa.Text(), postgresql_using="result_json::text"
    )
    op.alter_column(
        "timetable_runs", "files_json", type_=sa.Text(), postgresql_using="files_json::text"
    )
