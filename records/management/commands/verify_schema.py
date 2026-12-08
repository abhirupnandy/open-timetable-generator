import re

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, models

from accounts.models import User
from records.models import (
    AcademicGroup,
    Course,
    Faculty,
    GroupBlockedSlot,
    Room,
    RoomAllocation,
    School,
    SessionLock,
    Student,
    StudentGroupMembership,
    Subject,
    TeachingAssignment,
    Unavailability,
)
from timetable.models import TimetableRun

MODELS = (
    User,
    School,
    Course,
    Faculty,
    Room,
    RoomAllocation,
    Subject,
    AcademicGroup,
    Student,
    StudentGroupMembership,
    TeachingAssignment,
    Unavailability,
    GroupBlockedSlot,
    SessionLock,
    TimetableRun,
)


_RUN_PREDICATES = {
    "uq_timetable_runs_running": {"status='running'"},
    "uq_timetable_runs_published": {"published", "published=true", "published=1"},
}


def _index_predicate(cursor, table, index):
    if connection.vendor == "sqlite":
        cursor.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'index' AND tbl_name = %s AND name = %s",
            [table, index],
        )
        row = cursor.fetchone()
        parts = re.split(r"\bwhere\b", row[0] or "", maxsplit=1, flags=re.IGNORECASE) if row else []
        predicate = parts[1] if len(parts) == 2 else ""
    else:
        cursor.execute(
            """
            SELECT pg_get_expr(index_data.indpred, index_data.indrelid)
            FROM pg_index index_data JOIN pg_class index_name
              ON index_name.oid = index_data.indexrelid
            WHERE index_data.indrelid = to_regclass(%s) AND index_name.relname = %s
              AND index_data.indisvalid
            """,
            [table, index],
        )
        row = cursor.fetchone()
        predicate = (row[0] or "") if row else ""
    predicate = re.sub(r"::(?:character varying|text|boolean)\b", "", predicate)
    return re.sub(r'[\s"()]', "", predicate).rstrip(";")


class Command(BaseCommand):
    help = "Verify that Django's unmanaged models match the existing database schema."

    def handle(self, *args, **options):
        tables = set(connection.introspection.table_names())
        problems: list[str] = []
        with connection.cursor() as cursor:
            for model in MODELS:
                table = model._meta.db_table
                if table not in tables:
                    problems.append(f"missing table: {table}")
                    continue
                description = connection.introspection.get_table_description(cursor, table)
                actual = {column.name for column in description}
                expected = {field.column for field in model._meta.concrete_fields}
                missing = sorted(expected - actual)
                if missing:
                    problems.append(f"{table}: missing columns {', '.join(missing)}")
                constraints = connection.introspection.get_constraints(cursor, table)
                for constraint in model._meta.constraints:
                    if not isinstance(constraint, models.UniqueConstraint):
                        continue
                    actual_constraint = constraints.get(constraint.name, {})
                    columns = [model._meta.get_field(field).column for field in constraint.fields]
                    if (
                        not actual_constraint.get("unique")
                        or actual_constraint.get("columns") != columns
                    ):
                        problems.append(f"{table}: missing unique constraint {constraint.name}")
                    elif (
                        constraint.name in _RUN_PREDICATES
                        and _index_predicate(cursor, table, constraint.name)
                        not in _RUN_PREDICATES[constraint.name]
                    ):
                        problems.append(f"{table}: incorrect predicate for {constraint.name}")
        if problems:
            raise CommandError("Schema verification failed:\n" + "\n".join(problems))
        self.stdout.write(self.style.SUCCESS(f"Verified {len(MODELS)} Django table mappings."))
