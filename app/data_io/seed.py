"""Build configurable demonstration records using the workbook schema."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from itertools import batched, cycle

from pydantic import BaseModel, ConfigDict, Field

from app.core.timetable_config import FacultyWeeklyCapConfig
from app.db.models.academic_group import GroupType
from app.db.models.faculty import FacultyDesignation, FacultyTimePreference
from app.db.models.room import RoomType
from app.db.models.scheduling_rules import Weekday
from app.db.models.subject import SubjectType
from app.db.models.teaching_assignment import AssignmentMode


class SeedOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    prefix: str = Field(
        "DEMO",
        title="Dataset prefix",
        description="Start with a letter and use 2–10 uppercase letters or digits.",
        pattern=r"^[A-Z][A-Z0-9]{1,9}$",
        min_length=2,
        max_length=10,
    )
    schools: int = Field(2, ge=1, le=6, title="Schools")
    groups_per_school: int = Field(
        3, ge=1, le=6, title="Groups per school",
        description="Each group also gets up to two teaching batches.",
    )
    subjects_per_school: int = Field(
        4, ge=1, le=6, title="Subjects per school",
        description="Use at least four for the full subject, delivery, and faculty mix.",
    )
    students_per_group: int = Field(
        30, ge=0, le=100, title="Students per group", description="Use 0 to skip student rosters."
    )
    sessions_per_subject: int = Field(2, ge=1, le=2, title="Weekly sessions per subject and group")


@dataclass(frozen=True)
class SubjectProfile:
    kind: SubjectType
    mode: AssignmentMode
    designation: FacultyDesignation
    preference: FacultyTimePreference
    room_types: tuple[RoomType, ...] = ()
    duration: int = 1
    shared: bool = False


LAB_ROOMS = (RoomType.COMPUTER_LAB, RoomType.SPECIAL_LAB)
SUBJECT_PROFILES = (
    SubjectProfile(
        SubjectType.LECTURE, AssignmentMode.ONLINE,
        FacultyDesignation.PROFESSOR, FacultyTimePreference.ANY,
    ),
    SubjectProfile(
        SubjectType.LAB, AssignmentMode.IN_PERSON,
        FacultyDesignation.PHD_SCHOLAR, FacultyTimePreference.MORNING, LAB_ROOMS, duration=2,
    ),
    SubjectProfile(
        SubjectType.TUTORIAL, AssignmentMode.EITHER,
        FacultyDesignation.ASSOCIATE_PROFESSOR, FacultyTimePreference.AFTERNOON,
        (RoomType.CLASSROOM,), shared=True,
    ),
    SubjectProfile(
        SubjectType.LECTURE, AssignmentMode.IN_PERSON,
        FacultyDesignation.ASSISTANT_PROFESSOR, FacultyTimePreference.EVENING,
        (RoomType.LECTURE_HALL,),
    ),
    SubjectProfile(
        SubjectType.TUTORIAL, AssignmentMode.IN_PERSON,
        FacultyDesignation.PROFESSOR, FacultyTimePreference.ANY, (RoomType.CLASSROOM,),
    ),
    SubjectProfile(
        SubjectType.LAB, AssignmentMode.EITHER,
        FacultyDesignation.ASSISTANT_PROFESSOR, FacultyTimePreference.AFTERNOON,
        tuple(reversed(LAB_ROOMS)), duration=2,
    ),
)


def _add_school_groups(
    rows: dict[str, list[dict]], school: str, course: str, options: SeedOptions,
) -> tuple[list[str], list[str]]:
    groups = []
    batches = []
    students = options.students_per_group
    batch_sizes = [(students + 1) // 2, students // 2] if students >= 2 else [students]
    for group_number in range(1, options.groups_per_school + 1):
        group = f"{school}-G{group_number:02}"
        groups.append(group)
        rows["Groups"].append({
            "code": group, "name": f"{school} Group {group_number}", "group_type": GroupType.GROUP,
            "course_code": course, "capacity": max(students, 1),
        })
        student_number = 0
        for batch_number, size in enumerate(batch_sizes, start=1):
            batch = f"{group}-B{batch_number}"
            batches.append(batch)
            rows["Groups"].append({
                "code": batch, "name": f"{school} Group {group_number} Batch {batch_number}",
                "group_type": GroupType.BATCH, "course_code": course,
                "parent_group_code": group, "capacity": max(size, 1),
            })
            for _ in range(size):
                student_number += 1
                enrollment = f"{group}-E{student_number:03}"
                rows["StudentMemberships"].append({
                    "enrollment_number": enrollment, "group_code": batch,
                    "name": f"{group} Student {student_number}",
                    "email": f"{enrollment}@example.test",
                })
    return groups, batches


def seed_rows(options: SeedOptions) -> dict[str, list[dict]]:
    rows: dict[str, list[dict]] = defaultdict(list)
    schools = [f"{options.prefix}-S{number:02}" for number in range(1, options.schools + 1)]
    profiles = cycle(SUBJECT_PROFILES)
    preferred_days_off = cycle(Weekday)
    weekly_caps = FacultyWeeklyCapConfig().hours.as_dict()
    group_size = max(options.students_per_group, 1)
    room_capacities = {
        RoomType.LECTURE_HALL: max(group_size, 80),
        RoomType.COMPUTER_LAB: max((group_size + 1) // 2, 30),
        RoomType.SPECIAL_LAB: max((group_size + 1) // 2, 20),
        RoomType.CLASSROOM: max(group_size, 30),
    }

    for school_number, school in enumerate(schools, start=1):
        course = f"{school}-C1"
        rows["Schools"].append({"code": school, "name": f"{options.prefix} School {school_number}"})
        rows["Courses"].append({
            "code": course, "name": f"{school} Programme", "school_code": school,
            "duration_years": 3, "total_semesters": 6,
        })

        groups, batches = _add_school_groups(rows, school, course, options)
        for room_type, capacity in room_capacities.items():
            room = f"{school}-{room_type}"
            rows["Rooms"].append({
                "code": room, "name": f"{school} {room_type.replace('_', ' ').title()}",
                "room_type": room_type, "capacity": capacity, "school_code": school,
                "is_shared": school_number == 1 and room_type == RoomType.LECTURE_HALL,
            })
        if len(schools) > 1:
            rows["RoomAllocations"].append({
                "room_code": f"{school}-{RoomType.CLASSROOM}",
                "school_code": schools[school_number % len(schools)],
            })

        if options.subjects_per_school >= 4:
            profiles = cycle(SUBJECT_PROFILES)
        for subject_number in range(1, options.subjects_per_school + 1):
            profile = next(profiles)
            subject = f"{school}-SUB{subject_number:02}"
            rows["Subjects"].append({
                "code": subject, "name": f"{school} {profile.kind.title()} {subject_number}",
                "school_code": None if profile.shared else school, "subject_type": profile.kind,
            })
            targets = batches if profile.kind == SubjectType.LAB else groups
            # The solver applies weekly faculty caps to the sum of teaching periods.
            periods_per_target = options.sessions_per_subject * profile.duration
            per_instructor = weekly_caps[profile.designation] // periods_per_target
            room_types = cycle(profile.room_types or (None,))
            target_sets = batched(targets, per_instructor, strict=False)
            for instructor, target_set in enumerate(target_sets, start=1):
                faculty = f"{school}-F{subject_number:02}-{instructor:02}"
                rows["Faculty"].append({
                    "employee_id": faculty,
                    "name": f"{school} Instructor {subject_number}.{instructor}",
                    "email": f"{faculty.lower()}@example.test", "school_code": school,
                    "designation": profile.designation, "time_preference": profile.preference,
                    "preferred_day_off": next(preferred_days_off),
                })
                for target in target_set:
                    rows["Assignments"].append({
                        "subject_code": subject, "group_code": target,
                        "faculty_employee_id": faculty,
                        "sessions_per_week": options.sessions_per_subject,
                        "duration_periods": profile.duration, "mode": profile.mode,
                        "required_room_type": next(room_types),
                    })

    return dict(rows)
