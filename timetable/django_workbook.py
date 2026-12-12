"""Django ORM adapters for the existing workbook representation."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime

from django.db import IntegrityError, connection, transaction

from accounts.models import User
from app.data_io.importer import (
    ImportIssue,
    ImportResult,
    parse_workbook,
    student_profiles,
    validate,
)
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


def lock_scheduling_data() -> None:
    """Serialize workbook imports, seeding, and clearing within their transactions."""

    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [0x4F544744])


def import_workbook_django(data: bytes, *, replace: bool = True) -> ImportResult:
    """Validate and write scheduling data using the Django ORM."""

    parsed, issues = parse_workbook(data)
    if not issues:
        issues = validate(parsed)
    if issues:
        return ImportResult(ok=False, issues=issues)

    def records(name: str):
        return [record for _, record in parsed[name]]

    try:
        with transaction.atomic():
            lock_scheduling_data()
            account_scopes = []
            incoming_codes = {row["code"] for row in records("Schools")}
            if replace:
                school_codes = dict(School.objects.values_list("id", "code"))
                scoped_users = User.objects.select_for_update().exclude(school_id=None)
                account_scopes = [
                    (user_id, school_codes[school_id])
                    for user_id, school_id in scoped_users.values_list("id", "school_id")
                ]
                missing = {code for _, code in account_scopes} - incoming_codes
                if missing:
                    return ImportResult(ok=False, issues=[ImportIssue(
                        "Schools", None, "code",
                        "Schools with login accounts must be retained: "
                        + ", ".join(sorted(missing)),
                    )])
                User.objects.filter(id__in=[user_id for user_id, _ in account_scopes]).update(
                    school_id=None
                )
                for model in (
                    SessionLock,
                    GroupBlockedSlot,
                    Unavailability,
                    TeachingAssignment,
                    StudentGroupMembership,
                    Student,
                    AcademicGroup,
                    Subject,
                    RoomAllocation,
                    Room,
                    Faculty,
                    Course,
                    School,
                ):
                    if model is AcademicGroup:
                        AcademicGroup.objects.update(parent_group=None)
                    model.objects.all().delete()
            else:
                existing = list(
                    School.objects.filter(code__in=incoming_codes).values_list("code", flat=True)
                )
                if existing:
                    return ImportResult(ok=False, issues=[ImportIssue(
                        "Schools", None, "code",
                        f"School codes already exist: {', '.join(sorted(existing))}. "
                        "Choose a different dataset prefix.",
                    )])

            now = datetime.now(UTC)
            schools = {
                row["code"]: School.objects.create(
                    code=row["code"], name=row["name"], is_active=row["is_active"],
                    created_at=now, updated_at=now,
                )
                for row in records("Schools")
            }
            for user_id, school_code in account_scopes:
                User.objects.filter(id=user_id).update(school_id=schools[school_code].id)
            courses = {
                row["code"]: Course.objects.create(
                    code=row["code"], name=row["name"], school=schools[row["school_code"]],
                    duration_years=row["duration_years"], total_semesters=row["total_semesters"],
                    is_active=row["is_active"], created_at=now, updated_at=now,
                )
                for row in records("Courses")
            }
            faculty = {
                row["employee_id"]: Faculty.objects.create(
                    employee_id=row["employee_id"], name=row["name"], email=row["email"],
                    designation=row["designation"], time_preference=row["time_preference"] or "ANY",
                    preferred_day_off=row["preferred_day_off"],
                    allowed_days=row.get("allowed_days"), school=schools[row["school_code"]],
                    is_active=row["is_active"], created_at=now, updated_at=now,
                )
                for row in records("Faculty")
            }
            rooms = {
                row["code"]: Room.objects.create(
                    code=row["code"], name=row["name"], room_type=row["room_type"],
                    capacity=row["capacity"], school=schools.get(row["school_code"]),
                    is_shared=row["is_shared"], is_active=row["is_active"],
                    created_at=now, updated_at=now,
                )
                for row in records("Rooms")
            }
            for row in records("RoomAllocations"):
                RoomAllocation.objects.create(
                    room=rooms[row["room_code"]], school=schools[row["school_code"]],
                    is_active=row["is_active"], created_at=now, updated_at=now,
                )
            subjects = {
                row["code"]: Subject.objects.create(
                    code=row["code"], name=row["name"], subject_type=row["subject_type"],
                    school=schools.get(row.get("school_code")),
                    is_active=row["is_active"], created_at=now, updated_at=now,
                )
                for row in records("Subjects")
            }
            groups = {}
            for row in records("Groups"):
                groups[row["code"]] = AcademicGroup.objects.create(
                    code=row["code"], name=row["name"], group_type=row["group_type"],
                    course=courses[row["course_code"]], capacity=row["capacity"],
                    is_active=row["is_active"], created_at=now, updated_at=now,
                )
            for row in records("Groups"):
                if row["parent_group_code"]:
                    groups[row["code"]].parent_group = groups[row["parent_group_code"]]
                    groups[row["code"]].save(update_fields=["parent_group_id"])

            students = {
                student.enrollment_number: student.id
                for student in Student.objects.bulk_create(
                    Student(enrollment_number=number, **profile)
                    for number, profile in student_profiles(records("StudentMemberships")).items()
                )
            }
            StudentGroupMembership.objects.bulk_create(
                StudentGroupMembership(
                    student_id=students[row["enrollment_number"]],
                    academic_group_id=groups[row["group_code"]].id,
                )
                for row in records("StudentMemberships")
            )

            assignments = {}
            by_subject_group = defaultdict(list)
            for row in records("Assignments"):
                group = groups[row["group_code"]]
                assignment = TeachingAssignment.objects.create(
                    subject=subjects[row["subject_code"]], course=group.course,
                    academic_group=group, faculty=faculty[row["faculty_employee_id"]],
                    sessions_per_week=row["sessions_per_week"],
                    duration_periods=row["duration_periods"], mode=row["mode"],
                    required_room_type=row["required_room_type"],
                    allow_across_lunch=row["allow_across_lunch"], is_active=row["is_active"],
                    created_at=now, updated_at=now,
                )
                key = (row["subject_code"], row["group_code"], row["faculty_employee_id"])
                assignments[key] = assignment
                by_subject_group[(row["subject_code"], row["group_code"])].append(assignment)

            for row in records("Unavailability"):
                resource = (
                    faculty[row["resource_code"]]
                    if row["resource_type"] == "FACULTY"
                    else rooms[row["resource_code"]]
                )
                Unavailability.objects.create(
                    resource_type=row["resource_type"], resource_id=resource.id,
                    day=row["day"], start_period=row["start_period"],
                    end_period=row["end_period"], reason=row["reason"],
                    created_at=now, updated_at=now,
                )
            for row in records("GroupBlockedSlots"):
                GroupBlockedSlot.objects.create(
                    academic_group=groups[row["group_code"]], day=row["day"],
                    period=row["period"], label=row["label"], created_at=now, updated_at=now,
                )
            for row in records("SessionLocks"):
                key = (row["subject_code"], row["group_code"], row["faculty_employee_id"])
                assignment = (
                    assignments.get(key)
                    if row["faculty_employee_id"]
                    else by_subject_group[(row["subject_code"], row["group_code"])][0]
                )
                SessionLock.objects.create(
                    teaching_assignment=assignment, session_number=row["session_number"],
                    day=row["day"], start_period=row["start_period"],
                    room_id=rooms[row["room_code"]].id if row["room_code"] else None,
                    created_at=now, updated_at=now,
                )
        return ImportResult(ok=True, counts={name: len(rows) for name, rows in parsed.items()})
    except (IntegrityError, KeyError, IndexError) as exc:
        return ImportResult(
            ok=False,
            issues=[ImportIssue("(database)", None, None, f"import relationship failed: {exc}")],
        )


def export_rows_django() -> dict[str, list[dict[str, object]]]:
    schools = list(School.objects.order_by("id"))
    courses = list(Course.objects.order_by("id"))
    faculty = list(Faculty.objects.order_by("id"))
    rooms = list(Room.objects.order_by("id"))
    subjects = list(Subject.objects.order_by("id"))
    groups = list(AcademicGroup.objects.order_by("id"))
    assignments = list(TeachingAssignment.objects.order_by("id"))
    unavailability = list(Unavailability.objects.order_by("id"))
    blocked = list(GroupBlockedSlot.objects.order_by("id"))
    locks = list(SessionLock.objects.order_by("id"))

    school_code = {item.id: item.code for item in schools}
    course_code = {item.id: item.code for item in courses}
    faculty_code = {item.id: item.employee_id for item in faculty}
    room_code = {item.id: item.code for item in rooms}
    subject_code = {item.id: item.code for item in subjects}
    group_code = {item.id: item.code for item in groups}
    assignment_by_id = {item.id: item for item in assignments}

    rows: dict[str, list[dict[str, object]]] = {
        "Schools": [
            {"code": item.code, "name": item.name, "is_active": item.is_active}
            for item in schools
        ],
        "Courses": [
            {
                "code": item.code,
                "name": item.name,
                "school_code": school_code.get(item.school_id),
                "duration_years": item.duration_years,
                "total_semesters": item.total_semesters,
                "is_active": item.is_active,
            }
            for item in courses
        ],
        "Faculty": [
            {
                "employee_id": item.employee_id,
                "name": item.name,
                "email": item.email,
                "designation": item.designation,
                "time_preference": item.time_preference,
                "preferred_day_off": item.preferred_day_off,
                "allowed_days": item.allowed_days or None,
                "school_code": school_code.get(item.school_id),
                "is_active": item.is_active,
            }
            for item in faculty
        ],
        "Rooms": [
            {
                "code": item.code,
                "name": item.name,
                "room_type": item.room_type,
                "capacity": item.capacity,
                "school_code": school_code.get(item.school_id),
                "is_shared": item.is_shared,
                "is_active": item.is_active,
            }
            for item in rooms
        ],
        "Subjects": [
            {
                "code": item.code,
                "name": item.name,
                "subject_type": item.subject_type,
                "school_code": school_code.get(item.school_id),
                "is_active": item.is_active,
            }
            for item in subjects
        ],
        "Groups": [
            {
                "code": item.code,
                "name": item.name,
                "group_type": item.group_type,
                "course_code": course_code.get(item.course_id),
                "parent_group_code": group_code.get(item.parent_group_id),
                "capacity": item.capacity,
                "is_active": item.is_active,
            }
            for item in groups
        ],
        "StudentMemberships": [
            {"enrollment_number": number, "name": name, "email": email,
             "group_code": group_code[group_id]}
            for number, name, email, group_id in StudentGroupMembership.objects.order_by(
                "academic_group_id", "student__enrollment_number"
            ).values_list(
                "student__enrollment_number", "student__name", "student__email", "academic_group_id"
            )
        ],
        "Assignments": [
            {
                "subject_code": subject_code.get(item.subject_id),
                "group_code": group_code.get(item.academic_group_id),
                "faculty_employee_id": faculty_code.get(item.faculty_id),
                "sessions_per_week": item.sessions_per_week,
                "duration_periods": item.duration_periods,
                "mode": item.mode,
                "required_room_type": item.required_room_type,
                "allow_across_lunch": item.allow_across_lunch,
                "is_active": item.is_active,
            }
            for item in assignments
        ],
        "Unavailability": [
            {
                "resource_type": item.resource_type,
                "resource_code": (
                    faculty_code.get(item.resource_id)
                    if item.resource_type == "FACULTY"
                    else room_code.get(item.resource_id)
                ),
                "day": item.day,
                "start_period": item.start_period,
                "end_period": item.end_period,
                "reason": item.reason,
            }
            for item in unavailability
        ],
        "GroupBlockedSlots": [
            {
                "group_code": group_code.get(item.academic_group_id),
                "day": item.day,
                "period": item.period,
                "label": item.label,
            }
            for item in blocked
        ],
        "SessionLocks": [],
        "RoomAllocations": [
            {
                "room_code": room_code.get(item.room_id),
                "school_code": school_code.get(item.school_id),
                "is_active": item.is_active,
            }
            for item in RoomAllocation.objects.order_by("school_id", "room_id")
        ],
    }
    for item in locks:
        assignment = assignment_by_id.get(item.teaching_assignment_id)
        if assignment is None:
            continue
        rows["SessionLocks"].append(
            {
                "subject_code": subject_code.get(assignment.subject_id),
                "group_code": group_code.get(assignment.academic_group_id),
                "faculty_employee_id": faculty_code.get(assignment.faculty_id),
                "session_number": item.session_number,
                "day": item.day,
                "start_period": item.start_period,
                "room_code": room_code.get(item.room_id),
            }
        )
    return rows
