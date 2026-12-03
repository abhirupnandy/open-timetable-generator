from django.core.management.base import BaseCommand, CommandError
from django.db import connection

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
    TeachingAssignment,
    Unavailability,
    GroupBlockedSlot,
    SessionLock,
    TimetableRun,
)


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
        if problems:
            raise CommandError("Schema verification failed:\n" + "\n".join(problems))
        self.stdout.write(self.style.SUCCESS(f"Verified {len(MODELS)} Django table mappings."))
