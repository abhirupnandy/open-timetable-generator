"""Cascade school-owned scheduling data and retain unassigned rooms."""

import sqlalchemy as sa
from alembic import op

revision = "0018_school_cleanup"
down_revision = "0017_student_accounts"

FK_CHANGES = (
    ("courses", "courses_school_id_fkey", "school_id", "schools", "CASCADE"),
    ("faculty", "faculty_school_id_fkey", "school_id", "schools", "CASCADE"),
    ("subjects", "fk_subjects_school_id", "school_id", "schools", "CASCADE"),
    ("rooms", "rooms_school_id_fkey", "school_id", "schools", "SET NULL"),
    ("users", "fk_users_school_id_schools", "school_id", "schools", "CASCADE"),
    ("room_allocations", "room_allocations_school_id_fkey", "school_id", "schools", "CASCADE"),
    (
        "room_allocations", "room_allocations_allocated_by_user_id_fkey",
        "allocated_by_user_id", "users", "SET NULL",
    ),
    ("academic_groups", "academic_groups_course_id_fkey", "course_id", "courses", "CASCADE"),
    (
        "academic_groups", "academic_groups_parent_group_id_fkey",
        "parent_group_id", "academic_groups", "CASCADE",
    ),
    (
        "teaching_assignments", "teaching_assignments_course_id_fkey",
        "course_id", "courses", "CASCADE",
    ),
    (
        "teaching_assignments", "teaching_assignments_subject_id_fkey",
        "subject_id", "subjects", "CASCADE",
    ),
    (
        "teaching_assignments", "teaching_assignments_academic_group_id_fkey",
        "academic_group_id", "academic_groups", "CASCADE",
    ),
    (
        "teaching_assignments", "teaching_assignments_faculty_id_fkey",
        "faculty_id", "faculty", "CASCADE",
    ),
)


def upgrade() -> None:
    op.alter_column("rooms", "school_id", existing_type=sa.Integer(), nullable=True)
    for table, name, column, parent, action in FK_CHANGES:
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, parent, [column], ["id"], ondelete=action)

    op.execute("""
        CREATE FUNCTION prune_group_students() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM students AS student
            WHERE EXISTS (
                SELECT 1 FROM student_group_memberships AS membership
                WHERE membership.student_id = student.id AND membership.academic_group_id = OLD.id
            ) AND NOT EXISTS (
                SELECT 1 FROM student_group_memberships AS membership
                JOIN academic_groups AS other_group ON other_group.id = membership.academic_group_id
                WHERE membership.student_id = student.id AND other_group.id <> OLD.id
            );
            RETURN OLD;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER prune_group_students BEFORE DELETE ON academic_groups
        FOR EACH ROW EXECUTE FUNCTION prune_group_students()
    """)
    op.execute("""
        CREATE FUNCTION prune_school_unavailability() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            DELETE FROM unavailability
            WHERE (resource_type = 'FACULTY' AND resource_id IN (
                SELECT id FROM faculty WHERE school_id = OLD.id
            )) OR (resource_type = 'ROOM' AND resource_id IN (
                SELECT id FROM rooms WHERE school_id = OLD.id
            ));
            RETURN OLD;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER prune_school_unavailability BEFORE DELETE ON schools
        FOR EACH ROW EXECUTE FUNCTION prune_school_unavailability()
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM rooms WHERE school_id IS NULL)")):
        raise RuntimeError("Assign preserved rooms to schools before downgrading.")
    op.execute("DROP TRIGGER prune_school_unavailability ON schools")
    op.execute("DROP FUNCTION prune_school_unavailability()")
    op.execute("DROP TRIGGER prune_group_students ON academic_groups")
    op.execute("DROP FUNCTION prune_group_students()")
    for table, name, column, parent, _ in reversed(FK_CHANGES):
        op.drop_constraint(name, table, type_="foreignkey")
        op.create_foreign_key(name, table, parent, [column], ["id"])
    op.alter_column("rooms", "school_id", existing_type=sa.Integer(), nullable=False)
