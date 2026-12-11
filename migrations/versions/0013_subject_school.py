"""Allow school staff to own subjects before assigning them."""

import sqlalchemy as sa
from alembic import op

revision = "0013_subject_school"
down_revision = "0012_single_published_run"


def upgrade() -> None:
    op.add_column(
        "subjects",
        sa.Column(
            "school_id",
            sa.Integer(),
            sa.ForeignKey("schools.id", name="fk_subjects_school_id"),
            nullable=True,
        ),
    )
    op.execute("""
        UPDATE subjects
        SET school_id = (
            SELECT MIN(c.school_id)
            FROM teaching_assignments a JOIN courses c ON c.id = a.course_id
            WHERE a.subject_id = subjects.id
            GROUP BY a.subject_id
            HAVING COUNT(DISTINCT c.school_id) = 1
        )
    """)
    op.create_index("ix_subjects_school_id", "subjects", ["school_id"])


def downgrade() -> None:
    op.drop_index("ix_subjects_school_id", table_name="subjects")
    op.drop_constraint("fk_subjects_school_id", "subjects", type_="foreignkey")
    op.drop_column("subjects", "school_id")
