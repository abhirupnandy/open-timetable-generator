"""Allow selected teaching assignments in the staggered lunch period."""

import sqlalchemy as sa
from alembic import op

revision = "0022_staggered_lunch_period"
down_revision = "0021_symfony_run_default"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "teaching_assignments",
        sa.Column(
            "allow_during_staggered_lunch",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_column("teaching_assignments", "allow_during_staggered_lunch")
