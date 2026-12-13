"""Link local account permissions to immutable Keycloak identities."""

import sqlalchemy as sa
from alembic import op

revision = "0020_keycloak_identity"
down_revision = "0019_run_executor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("keycloak_issuer", sa.String(255)))
    op.add_column("users", sa.Column("keycloak_subject", sa.String(255)))
    op.create_unique_constraint(
        "uq_users_keycloak_identity", "users", ["keycloak_issuer", "keycloak_subject"]
    )
    op.create_check_constraint(
        "ck_users_keycloak_identity_pair",
        "users",
        "(keycloak_issuer IS NULL) = (keycloak_subject IS NULL)",
    )


def downgrade() -> None:
    op.drop_constraint("ck_users_keycloak_identity_pair", "users", type_="check")
    op.drop_constraint("uq_users_keycloak_identity", "users", type_="unique")
    op.drop_column("users", "keycloak_subject")
    op.drop_column("users", "keycloak_issuer")
