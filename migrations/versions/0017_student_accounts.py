"""Link student accounts to roster enrollment numbers."""

import sqlalchemy as sa
from alembic import op

revision = "0017_student_accounts"
down_revision = "0016_postgres_json_fields"


def upgrade() -> None:
    op.execute("ALTER TYPE userrole ADD VALUE 'STUDENT'")
    op.add_column("users", sa.Column("student_enrollment_number", sa.String(50), nullable=True))


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM users WHERE role = 'STUDENT')")):
        raise RuntimeError("Remove or reassign student accounts before downgrading")
    op.drop_column("users", "student_enrollment_number")
    op.execute("ALTER TYPE userrole RENAME TO userrole_with_student")
    op.execute("CREATE TYPE userrole AS ENUM ('ADMIN', 'COORDINATOR', 'FACULTY')")
    op.execute("ALTER TABLE users ALTER COLUMN role TYPE userrole USING role::text::userrole")
    op.execute("DROP TYPE userrole_with_student")
