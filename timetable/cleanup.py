"""Apply explicitly scoped scheduling data cleanup using database cascades."""

from __future__ import annotations

from typing import Annotated, Literal

from django.db import transaction
from pydantic import BaseModel, ConfigDict, Field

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

from .django_workbook import lock_scheduling_data
from .models import TimetableRun


class CleanupOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    mode: Literal["all", "schools", "batches"]
    ids: list[Annotated[int, Field(gt=0, le=2147483647)]] = Field(default_factory=list)
    confirm: Literal[True]


class CleanupError(ValueError):
    pass


def cleanup_scheduling_data(options: CleanupOptions) -> dict:
    if options.mode == "all" and options.ids:
        raise CleanupError("Clear all works without a selection.")
    if options.mode != "all" and not options.ids:
        raise CleanupError("Select at least one record to clear.")

    models = {
        "schools": School, "courses": Course, "faculty": Faculty, "subjects": Subject,
        "groups": AcademicGroup, "students": Student, "student_memberships": StudentGroupMembership,
        "teaching_assignments": TeachingAssignment, "room_allocations": RoomAllocation,
        "unavailability": Unavailability, "session_locks": SessionLock,
        "group_blocked_slots": GroupBlockedSlot,
    }

    with transaction.atomic():
        lock_scheduling_data()
        if TimetableRun.objects.filter(status="running").exists():
            raise CleanupError("Finish or cancel the active timetable run before clearing data.")

        if options.mode == "schools":
            selected = School.objects.filter(id__in=options.ids)
        elif options.mode == "batches":
            selected = AcademicGroup.objects.filter(id__in=options.ids, group_type="BATCH")
        else:
            selected = School.objects.all()
        locked_ids = set(selected.select_for_update().values_list("id", flat=True))
        if options.mode != "all" and locked_ids != set(options.ids):
            raise CleanupError("A selected record is no longer available. Review the selection.")

        before = {name: model.objects.count() for name, model in models.items()}
        scoped_accounts = User.objects.filter(school_id__isnull=False)
        accounts_before = scoped_accounts.count()
        selected.delete()
        if options.mode == "all":
            Subject.objects.all().delete()
            Student.objects.all().delete()
            Unavailability.objects.all().delete()
            TimetableRun.objects.filter(published=True).update(published=False)

        removed = {name: count - models[name].objects.count() for name, count in before.items()}
        removed["school_accounts"] = accounts_before - scoped_accounts.count()
        return {"removed": removed, "rooms_retained": Room.objects.count()}
