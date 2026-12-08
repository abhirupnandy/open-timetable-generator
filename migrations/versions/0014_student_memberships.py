"""Store synthetic student identities and academic-group memberships."""

import sqlalchemy as sa
from alembic import op

revision = "0014_student_memberships"
down_revision = "0013_subject_school"


def upgrade() -> None:
    op.create_table(
        "students",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(50), nullable=False, unique=True),
    )
    op.create_table(
        "student_group_memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "academic_group_id",
            sa.Integer(),
            sa.ForeignKey("academic_groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "student_id",
            sa.Integer(),
            sa.ForeignKey("students.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.UniqueConstraint("academic_group_id", "student_id", name="uq_student_group_membership"),
    )
    op.create_index(
        "ix_student_group_memberships_student_id", "student_group_memberships", ["student_id"]
    )


def downgrade() -> None:
    op.drop_table("student_group_memberships")
    op.drop_table("students")
