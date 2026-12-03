"""assign optional school scope to login accounts

Revision ID: 0007_user_school_scope
Revises: 0006_run_lifecycle
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007_user_school_scope"
down_revision: str | Sequence[str] | None = "0009_faculty_allowed_days"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "school_id" in {column["name"] for column in inspector.get_columns("users")}:
        return
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("school_id", sa.Integer(), nullable=True))
        batch.create_index("ix_users_school_id", ["school_id"], unique=False)
        batch.create_foreign_key(
            "fk_users_school_id_schools", "schools", ["school_id"], ["id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("fk_users_school_id_schools", type_="foreignkey")
        batch.drop_index("ix_users_school_id")
        batch.drop_column("school_id")
