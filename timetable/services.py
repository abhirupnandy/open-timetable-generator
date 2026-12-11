"""Django-backed adapters for the framework-independent scheduling domain."""

from __future__ import annotations

from collections import defaultdict

from app.core.timetable_config import TimetableConfig, load_timetable_config
from app.domain.db_input import unavailability_to_availability
from app.domain.input_builder import build_timetable_input, resolve_joint_groups
from app.domain.room import RoomType, SchedulingRoom
from app.domain.timetable import Day, GroupBlockedSlot, SessionLock
from records import models as record_models


def build_timetable_input_from_django(
    *,
    config: TimetableConfig | None = None,
    previous_placements=None,
):
    """Build the same ``TimetableInput`` contract used by the current solver."""

    config = config or load_timetable_config()
    calendar = config.calendar
    days = tuple(Day(day) for day in calendar.days)
    periods_per_day = calendar.periods_per_day

    assignments = tuple(
        record_models.TeachingAssignment.objects.filter(is_active=True)
        .select_related("subject", "course", "academic_group", "faculty")
        .order_by("id")
    )
    groups = tuple(
        record_models.AcademicGroup.objects.filter(is_active=True)
        .select_related("course", "parent_group")
        .order_by("id")
    )
    student_ids = defaultdict(list)
    for group_id, student_id in record_models.StudentGroupMembership.objects.filter(
        academic_group__is_active=True
    ).order_by("student_id").values_list("academic_group_id", "student_id"):
        student_ids[group_id].append(student_id)
    faculty = tuple(
        record_models.Faculty.objects.filter(is_active=True).select_related("school").order_by("id")
    )
    rooms = tuple(
        record_models.Room.objects.filter(is_active=True).select_related("school").order_by("id")
    )
    unavailability = tuple(record_models.Unavailability.objects.all().order_by("id"))

    faculty_records = [
        (item.resource_id, Day(item.day), item.start_period, item.end_period)
        for item in unavailability
        if item.resource_type == "FACULTY"
    ]
    for member in faculty:
        if member.allowed_days:
            allowed = set(member.allowed_days)
            faculty_records.extend(
                (member.id, day, 1, periods_per_day)
                for day in days
                if day.value not in allowed
            )

    room_records = [
        (item.resource_id, Day(item.day), item.start_period, item.end_period)
        for item in unavailability
        if item.resource_type == "ROOM"
    ]

    group_blocks = tuple(
        GroupBlockedSlot(
            academic_group_id=item.academic_group_id,
            day=Day(item.day),
            period=item.period,
            label=item.label or "",
        )
        for item in (
            record_models.GroupBlockedSlot.objects.select_related("academic_group").order_by("id")
        )
    )
    session_locks = tuple(
        SessionLock(
            session_id=f"assignment:{item.teaching_assignment_id}:session:{item.session_number}",
            day=Day(item.day),
            start_period=item.start_period,
            room_id=item.room_id,
        )
        for item in record_models.SessionLock.objects.all().order_by("id")
    )

    allocations = defaultdict(list)
    for room_id, school_id in record_models.RoomAllocation.objects.filter(
        is_active=True
    ).values_list("room_id", "school_id"):
        allocations[room_id].append(school_id)

    scheduling_rooms = tuple(
        SchedulingRoom(
            id=room.id,
            room_type=RoomType(room.room_type),
            capacity=room.capacity,
            is_shared=room.is_shared,
            school_id=room.school_id,
            allocated_school_ids=tuple(allocations[room.id]),
        )
        for room in rooms
    )

    return build_timetable_input(
        assignments,
        days=days,
        periods_per_day=periods_per_day,
        calendar=calendar,
        academic_group_capacities={
            group.id: group.capacity for group in groups if group.capacity is not None
        },
        academic_group_parent_ids={group.id: group.parent_group_id for group in groups},
        academic_group_student_ids={key: tuple(ids) for key, ids in student_ids.items()} or None,
        joint_group_members=resolve_joint_groups(
            config.joint_groups,
            {group.code: (group.id, group.course.school_id) for group in groups}
            if config.joint_groups else {},
        ),
        faculty_designations={member.id: member.designation for member in faculty},
        faculty_time_preferences={member.id: member.time_preference for member in faculty},
        faculty_availability=(
            unavailability_to_availability(
                faculty_records, days=days, periods_per_day=periods_per_day
            )
            or None
        ),
        room_availability=(
            unavailability_to_availability(
                room_records, days=days, periods_per_day=periods_per_day
            )
            or None
        ),
        rooms=scheduling_rooms,
        group_blocked_slots=group_blocks,
        session_locks=session_locks,
        faculty_preferred_day_off={
            member.id: Day(member.preferred_day_off)
            for member in faculty
            if member.preferred_day_off
        }
        or None,
        previous_placements=previous_placements,
        course_school_ids={row.course_id: row.course.school_id for row in assignments},
    )


def load_render_metadata_from_django() -> tuple:
    """Load the rendering metadata contract without a SQLAlchemy session."""

    subjects = record_models.Subject.objects.filter(is_active=True)
    groups = record_models.AcademicGroup.objects.filter(is_active=True)
    faculty = record_models.Faculty.objects.filter(is_active=True)
    rooms = record_models.Room.objects.filter(is_active=True)
    courses = record_models.Course.objects.filter(is_active=True)
    return (
        {item.id: item.name for item in subjects},
        {item.id: (item.code, item.name) for item in groups},
        {item.id: item.name for item in faculty},
        {item.id: item.code for item in rooms},
        {item.id: (item.code, item.name) for item in courses},
        {item.id: (item.employee_id, item.designation) for item in faculty},
    )
