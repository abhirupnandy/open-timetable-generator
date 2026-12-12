import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from django.test import Client  # noqa: E402

from accounts.models import User  # noqa: E402
from app.core.timetable_config import TimetableConfig  # noqa: E402
from app.data_io.seed import SeedOptions, seed_rows  # noqa: E402
from app.data_io.workbook import build_workbook, workbook_bytes  # noqa: E402
from app.db.models import AssignmentMode, GroupType, RoomType, SubjectType  # noqa: E402
from app.db.models.faculty import FacultyDesignation, FacultyTimePreference  # noqa: E402
from app.domain.problem import SchedulingProblem  # noqa: E402
from app.domain.validator import validate_timetable  # noqa: E402
from app.optimisation.solver import solve  # noqa: E402
from records.models import (  # noqa: E402
    Faculty,
    Room,
    School,
    StudentGroupMembership,
    TeachingAssignment,
)
from timetable.django_workbook import import_workbook_django  # noqa: E402
from timetable.services import build_timetable_input_from_django  # noqa: E402


def test_seed_adds_configured_records_without_replacing_existing_data(django_database):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    now = datetime.now(UTC)
    coordinator = User.objects.create(
        username="coordinator", full_name="", password_hash="", role="COORDINATOR",
        school_id=school.id, is_active=True, created_at=now, updated_at=now,
    )
    original_assignments = set(TeachingAssignment.objects.values_list("id", flat=True))
    admin = SimpleNamespace(role="ADMIN", school_id=None)
    path = "/api/v1/data/seed"
    client = Client()
    options = {
        "prefix": "TRAIN",
        "schools": 2,
        "groups_per_school": 2,
        "subjects_per_school": 3,
        "students_per_group": 4,
        "sessions_per_subject": 1,
    }

    with patch("records.views._token_user", return_value=coordinator):
        assert client.get(path).status_code == 403
        assert client.post(path, options, content_type="application/json").status_code == 403

    with patch("records.views._token_user", return_value=admin):
        schema = client.get(path).json()["properties"]
        assert schema["students_per_group"]["minimum"] == 0

        invalid = client.post(
            path, {**options, "groups_per_school": 0}, content_type="application/json"
        ).json()
        assert not invalid["ok"]
        assert invalid["issues"][0]["column"] == "Groups per school"
        assert not School.objects.filter(code__startswith="TRAIN-").exists()

        result = client.post(path, options, content_type="application/json").json()
        assert result["ok"], result["issues"]
        assert result["counts"] == {
            "Schools": 2, "Courses": 2, "Faculty": 6, "Rooms": 8, "Subjects": 6, "Groups": 12,
            "StudentMemberships": 16, "Assignments": 16, "GroupBlockedSlots": 0,
            "Unavailability": 0, "SessionLocks": 0, "RoomAllocations": 2,
        }
        assert StudentGroupMembership.objects.filter(
            academic_group__course__school__code__startswith="TRAIN-",
        ).count() == 16
        assert set(TeachingAssignment.objects.filter(
            course__school__code__startswith="TRAIN-",
        ).values_list("sessions_per_week", flat=True)) == {1}
        duplicate = client.post(path, options, content_type="application/json").json()
        assert not duplicate["ok"]
        assert "different dataset prefix" in duplicate["issues"][0]["message"]
        assert School.objects.filter(code__startswith="TRAIN-").count() == 2

    assert School.objects.get(code="SOET").id == school.id
    coordinator.refresh_from_db()
    assert coordinator.school_id == school.id
    assert original_assignments <= set(TeachingAssignment.objects.values_list("id", flat=True))


def test_mixed_seed_builds_a_valid_timetable(django_database):
    rows = seed_rows(SeedOptions(schools=1, groups_per_school=2, students_per_group=5))
    result = import_workbook_django(workbook_bytes(build_workbook(rows)), replace=False)
    assert result.ok, result.issues
    assert set(Room.objects.values_list("room_type", flat=True)) == set(RoomType)
    assert set(Faculty.objects.values_list("designation", flat=True)) == set(FacultyDesignation)
    assert set(Faculty.objects.values_list("time_preference", flat=True)) == set(
        FacultyTimePreference
    )
    assignments = TeachingAssignment.objects.select_related("subject", "academic_group")
    assert {assignment.mode for assignment in assignments} == set(AssignmentMode)
    assert {assignment.subject.subject_type for assignment in assignments} == set(SubjectType)
    assert {
        assignment.required_room_type for assignment in assignments
        if assignment.mode != AssignmentMode.ONLINE
    } == set(RoomType)
    assert all(
        (assignment.academic_group.group_type == GroupType.BATCH)
        == (assignment.subject.subject_type == SubjectType.LAB)
        for assignment in assignments
    )
    assert StudentGroupMembership.objects.count() == 10

    config = TimetableConfig.model_validate({
        "hard": {"role_restrictions": {"enabled": True}}, "solver": {"max_time_seconds": 5},
    })
    data = build_timetable_input_from_django(config=config)
    solution = solve(SchedulingProblem(timetable_input=data), config)
    assert len(solution.timetable.placements) == 20
    validation = validate_timetable(
        solution.timetable, data.academic_group_parent_ids, timetable_input=data, config=config,
    )
    assert validation.is_valid
