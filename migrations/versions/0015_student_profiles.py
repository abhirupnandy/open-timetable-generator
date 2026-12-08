"""Identify students by enrollment number and store their roster details."""

import sqlalchemy as sa
from alembic import op

revision = "0015_student_profiles"
down_revision = "0014_student_memberships"


def upgrade() -> None:
    op.alter_column("students", "code", new_column_name="enrollment_number")
    op.add_column("students", sa.Column("name", sa.String(150)))
    op.add_column("students", sa.Column("email", sa.String(254)))


def downgrade() -> None:
    op.drop_column("students", "email")
    op.drop_column("students", "name")
    op.alter_column("students", "enrollment_number", new_column_name="code")
