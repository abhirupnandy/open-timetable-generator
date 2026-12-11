"""add constraint inputs: unavailability, group blocks, locks, lunch/day-off fields

Revision ID: 0003_constraint_inputs
Revises: 68bc1438379b
Create Date: 2026-11-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_constraint_inputs"
down_revision: str | Sequence[str] | None = "68bc1438379b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WEEKDAYS = ("MONDAY", "TUESDAY", "WEDNESDAY", "THURSDAY", "FRIDAY", "SATURDAY")
WEEKDAY = postgresql.ENUM(*WEEKDAYS, name="weekday", create_type=False)
RESOURCE_TYPE = postgresql.ENUM("FACULTY", "ROOM", name="resource_type", create_type=False)


def upgrade() -> None:
    bind = op.get_bind()
    WEEKDAY.create(bind, checkfirst=True)
    RESOURCE_TYPE.create(bind, checkfirst=True)
    op.add_column("teaching_assignments", sa.Column("allow_across_lunch", sa.Boolean()))
    op.add_column("faculty", sa.Column("preferred_day_off", WEEKDAY))

    op.create_table(
        "unavailability",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "resource_type",
            RESOURCE_TYPE,
            nullable=False,
        ),
        sa.Column("resource_id", sa.Integer(), nullable=False),
        sa.Column("day", WEEKDAY, nullable=False),
        sa.Column("start_period", sa.Integer(), nullable=False),
        sa.Column("end_period", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_unavailability_resource_id", "unavailability", ["resource_id"])

    op.create_table(
        "group_blocked_slots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("academic_group_id", sa.Integer(), nullable=False),
        sa.Column("day", WEEKDAY, nullable=False),
        sa.Column("period", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["academic_group_id"], ["academic_groups.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("academic_group_id", "day", "period"),
    )
    op.create_index(
        "ix_group_blocked_slots_academic_group_id",
        "group_blocked_slots",
        ["academic_group_id"],
    )

    op.create_table(
        "session_locks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("teaching_assignment_id", sa.Integer(), nullable=False),
        sa.Column("session_number", sa.Integer(), nullable=False),
        sa.Column("day", WEEKDAY, nullable=False),
        sa.Column("start_period", sa.Integer(), nullable=False),
        sa.Column("room_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["teaching_assignment_id"], ["teaching_assignments.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["room_id"], ["rooms.id"]),
        sa.UniqueConstraint("teaching_assignment_id", "session_number"),
    )
    op.create_index(
        "ix_session_locks_teaching_assignment_id",
        "session_locks",
        ["teaching_assignment_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_session_locks_teaching_assignment_id", table_name="session_locks")
    op.drop_table("session_locks")
    op.drop_index("ix_group_blocked_slots_academic_group_id", table_name="group_blocked_slots")
    op.drop_table("group_blocked_slots")
    op.drop_index("ix_unavailability_resource_id", table_name="unavailability")
    op.drop_table("unavailability")

    op.drop_column("faculty", "preferred_day_off")
    op.drop_column("teaching_assignments", "allow_across_lunch")

    WEEKDAY.drop(op.get_bind(), checkfirst=True)
    RESOURCE_TYPE.drop(op.get_bind(), checkfirst=True)
