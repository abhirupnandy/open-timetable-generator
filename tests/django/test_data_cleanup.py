import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from django.db import connection  # noqa: E402
from django.test import Client  # noqa: E402

from accounts.models import User  # noqa: E402
from app.data_io.workbook import build_workbook, workbook_bytes  # noqa: E402
from records.models import (  # noqa: E402
    AcademicGroup,
    Course,
    Faculty,
    Room,
    School,
    Student,
    StudentGroupMembership,
    Subject,
    TeachingAssignment,
)
from timetable.django_workbook import export_rows_django, import_workbook_django  # noqa: E402


def test_database_school_delete_cascades_and_preserves_original_rooms(django_database):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    other_school = School.objects.get(code="SOM")
    room_ids = set(Room.objects.filter(school=school).values_list("id", flat=True))
    school_groups = list(AcademicGroup.objects.filter(course__school=school)[:2])
    other_group = AcademicGroup.objects.filter(course__school=other_school).first()
    assert len(school_groups) == 2 and other_group
    for number, groups in [
        ("LOCAL1", school_groups),
        ("CROSS1", [*school_groups, other_group]),
    ]:
        student = Student.objects.create(enrollment_number=number)
        for group in groups:
            StudentGroupMembership.objects.create(academic_group=group, student=student)
    now = datetime.now(UTC)
    user = User.objects.create(
        school_id=school.id, username="scoped-admin", full_name="", password_hash="",
        role="ADMIN", is_active=True, created_at=now, updated_at=now,
    )

    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM schools WHERE id = %s", [school.id])

    assert not Course.objects.filter(school_id=school.id).exists()
    assert not Faculty.objects.filter(school_id=school.id).exists()
    assert not Subject.objects.filter(school_id=school.id).exists()
    assert not User.objects.filter(pk=user.id).exists()
    assert not Student.objects.filter(enrollment_number="LOCAL1").exists()
    membership = StudentGroupMembership.objects.get(student__enrollment_number="CROSS1")
    assert membership.academic_group_id == other_group.id
    assert School.objects.filter(pk=other_school.id).exists()
    assert set(Room.objects.filter(school_id=None).values_list("id", flat=True)) == room_ids
    assert School.objects.count() == 2
    assert import_workbook_django(workbook_bytes(build_workbook(export_rows_django()))).ok
    assert Room.objects.filter(school_id=None).count() == len(room_ids)


def test_cleanup_clears_selected_batches_or_all_and_requires_global_confirmation(django_database):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    batch = AcademicGroup.objects.filter(course__school=school, group_type="BATCH").first()
    assert batch and batch.parent_group_id
    room_ids = set(Room.objects.values_list("id", flat=True))
    coordinator = SimpleNamespace(role="COORDINATOR", school_id=school.id)
    admin = SimpleNamespace(role="ADMIN", school_id=None)
    client = Client()
    path = "/api/v1/data/cleanup"
    selection = {"mode": "batches", "ids": [batch.id], "confirm": True}

    with patch("records.views._token_user", return_value=coordinator):
        assert client.post(path, selection, content_type="application/json").status_code == 403

    with patch("records.views._token_user", return_value=admin):
        assert client.post(
            path, {**selection, "confirm": False}, content_type="application/json"
        ).status_code == 422
        assert client.post(
            path, {**selection, "ids": [batch.parent_group_id]}, content_type="application/json"
        ).status_code == 409
        result = client.post(path, selection, content_type="application/json")
        assert result.status_code == 200, result.json()
        assert result.json()["removed"]["groups"] == 1
        assert not TeachingAssignment.objects.filter(academic_group_id=batch.id).exists()
        assert AcademicGroup.objects.filter(pk=batch.parent_group_id).exists()

        result = client.post(
            path, {"mode": "all", "confirm": True}, content_type="application/json"
        )
        assert result.status_code == 200, result.json()
        assert result.json()["rooms_retained"] == len(room_ids)

    for model in (School, Course, Faculty, Subject, AcademicGroup, TeachingAssignment, Student):
        assert not model.objects.exists()
    assert set(Room.objects.filter(school_id=None).values_list("id", flat=True)) == room_ids
