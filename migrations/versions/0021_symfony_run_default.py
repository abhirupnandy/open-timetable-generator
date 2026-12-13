"""Make Symfony the default executor for new timetable runs."""

from alembic import op

revision = "0021_symfony_run_default"
down_revision = "0020_keycloak_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("timetable_runs", "executor", server_default="symfony")


def downgrade() -> None:
    op.alter_column("timetable_runs", "executor", server_default="django")
