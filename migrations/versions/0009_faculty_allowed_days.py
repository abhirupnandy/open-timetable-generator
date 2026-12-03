"""restrict faculty to selected weekdays

Revision ID: 0009_faculty_allowed_days
Revises: 0008_run_edit_lineage
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_faculty_allowed_days"
down_revision: str | Sequence[str] | None = "0008_run_edit_lineage"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("faculty") as batch:
        batch.add_column(sa.Column("allowed_days", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("faculty") as batch:
        batch.drop_column("allowed_days")
