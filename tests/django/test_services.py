import os

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from timetable.services import build_timetable_input_from_django  # noqa: E402


def test_django_solver_adapter_returns_domain_input(django_database):
    result = build_timetable_input_from_django()
    assert result.days
    assert result.periods_per_day > 0
    assert isinstance(result.sessions, tuple)


def test_student_roster_import_creates_batches_and_reuses_student_profiles(django_database):
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.core.files.uploadedfile import SimpleUploadedFile
    from django.test import Client

    from app.data_io.workbook import build_workbook, student_roster_template, workbook_bytes
    from records.models import AcademicGroup, Student
    from timetable.django_workbook import export_rows_django, import_workbook_django

    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    year = AcademicGroup.objects.get(code="CSE-Y1-A")
    cohort = AcademicGroup.objects.get(code="ECE-Y1-A")
    outside = AcademicGroup.objects.get(code="MBA-Y1-A")
    client = Client()

    def post_roster(rows, **fields):
        workbook = student_roster_template()
        for row in rows:
            workbook["Students"].append(row)
        return client.post("/api/v1/data/student-roster", {
            "workbook": SimpleUploadedFile("roster.xlsx", workbook_bytes(workbook)),
            "email_domain": "example.edu",
            **fields,
        }).json()

    global_admin = SimpleNamespace(role="ADMIN", school_id=None)
    with patch("records.views._token_user", return_value=global_admin):
        target = {
            "course_id": year.course_id, "parent_group_id": year.id, "group_type": "BATCH",
            "code": "CSE-NEW", "name": "New batch",
        }
        assert not post_roster([("00042", "Mira Anand"), ("00042", "Kiran Rao")], **target)["ok"]
        assert not AcademicGroup.objects.filter(code="CSE-NEW").exists()
        assert not Student.objects.filter(enrollment_number="00042").exists()
        assert post_roster([("00042", "Mira Anand")], **target)["ok"]
        assert post_roster(
            [("00042", "Mira Anand"), ("00043", "Tara Sen")], group_id=cohort.id
        )["ok"]
        assert post_roster([("00042", "Mira T. Anand")], group_id=cohort.id, replace="on")["ok"]
        assert list(cohort.students.values_list("enrollment_number", flat=True)) == ["00042"]

    batch = AcademicGroup.objects.get(code="CSE-NEW")
    assert batch.parent_group_id == year.id
    user = SimpleNamespace(role="ADMIN", school_id=year.course.school_id)
    with patch("records.views._token_user", return_value=user):
        for group in (batch, cohort):
            url = f"/api/v1/groups/{group.id}/students"
            response = client.put(url, {"student_codes": ["00042"]}, "application/json")
            assert response.status_code == 200
            assert client.get(url).json() == {"student_codes": ["00042"]}
        assert client.get(f"/api/v1/groups/{outside.id}/students").status_code == 404
        assert client.put(
            f"/api/v1/groups/{outside.id}/students",
            {"student_codes": ["00042"]},
            "application/json",
        ).status_code == 404

    student = Student.objects.get(enrollment_number="00042")
    assert (student.name, student.email) == ("Mira T. Anand", "00042@example.edu")
    assert set(student.groups.values_list("id", flat=True)) == {batch.id, cohort.id}
    timetable_input = build_timetable_input_from_django()
    rosters = timetable_input.academic_group_student_ids
    assert rosters[batch.id] == rosters[cohort.id] == (student.id,)
    assert timetable_input.academic_group_capacities[batch.id] == 1
    rows = export_rows_django()
    assert {
        row["group_code"] for row in rows["StudentMemberships"]
        if row["enrollment_number"] == "00042"
    } == {batch.code, cohort.code}
    assert import_workbook_django(workbook_bytes(build_workbook(rows))).ok
    imported = Student.objects.get(enrollment_number="00042")
    assert imported.groups.count() == 2
    assert (imported.name, imported.email) == ("Mira T. Anand", "00042@example.edu")


def test_workbook_replacement_preserves_account_school_by_code(django_database):
    from datetime import UTC, datetime

    from accounts.models import User
    from app.data_io.workbook import build_workbook, workbook_bytes
    from records.models import School
    from timetable.django_workbook import export_rows_django, import_workbook_django

    sample = workbook_bytes(build_workbook(examples=True))
    assert import_workbook_django(sample).ok
    school = School.objects.get(code="SOET")
    now = datetime.now(UTC)
    admin = User.objects.create(
        username="school-admin",
        full_name="School Admin",
        password_hash="unused",
        role="ADMIN",
        school_id=school.id,
        is_active=True,
        created_at=now,
        updated_at=now,
    )

    assert not import_workbook_django(workbook_bytes(build_workbook())).ok
    admin.refresh_from_db()
    assert admin.school_id == school.id

    rows = export_rows_django()
    row = next(row for row in rows["Schools"] if row["code"] == "SOET")
    row["name"] = "Renamed school"
    rows["Schools"].reverse()
    result = import_workbook_django(workbook_bytes(build_workbook(rows)))
    assert result.ok, result.issues
    admin.refresh_from_db()
    assert admin.school_id == School.objects.get(code="SOET", name="Renamed school").id


def test_historical_results_keep_the_recorded_school_after_course_transfer(django_database):
    from types import SimpleNamespace

    from app.data_io.workbook import build_workbook, workbook_bytes
    from records.models import Course, School
    from timetable.django_workbook import import_workbook_django
    from timetable.exports import scoped_result

    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    original = School.objects.get(code="SOET")
    new_owner = School.objects.get(code="SOM")
    Course.objects.filter(code="CSE").update(school=new_owner)
    result = {
        "entries": [
            {
                "session_id": "snapshot",
                "course_code": "CSE",
                "group_code": "Y1",
                "school": original.name,
                "school_code": original.code,
            },
            {
                "session_id": "legacy",
                "course_code": "CSE",
                "group_code": "Y1",
                "school": original.name,
            },
            {"session_id": "unknown", "course_code": "CSE", "group_code": "Y1"},
        ]
    }
    original_admin = SimpleNamespace(role="ADMIN", school_id=original.id)
    current_admin = SimpleNamespace(role="ADMIN", school_id=new_owner.id)

    assert not scoped_result(current_admin, result)["entries"]
    visible = scoped_result(original_admin, result)["entries"]
    assert [entry["session_id"] for entry in visible] == ["snapshot", "legacy"]

    School.objects.filter(id=original.id).update(name="Renamed school")
    visible = scoped_result(original_admin, result)["entries"]
    assert [entry["session_id"] for entry in visible] == ["snapshot"]


def test_schema_verification_detects_missing_run_index(django_database):
    from io import StringIO

    from django.core.management import call_command
    from django.core.management.base import CommandError
    from django.db import connection

    call_command("verify_schema", stdout=StringIO())
    with connection.cursor() as cursor:
        cursor.execute("DROP INDEX uq_timetable_runs_running")
    with pytest.raises(CommandError, match="missing unique constraint uq_timetable_runs_running"):
        call_command("verify_schema", stdout=StringIO())

    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE UNIQUE INDEX uq_timetable_runs_running "
            "ON timetable_runs(status) WHERE status = 'queued'"
        )
    with pytest.raises(CommandError, match="incorrect predicate for uq_timetable_runs_running"):
        call_command("verify_schema", stdout=StringIO())


def test_school_subject_can_be_assigned_before_it_has_any_assignments(django_database):
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.test import Client

    from app.data_io.workbook import build_workbook, workbook_bytes
    from records.models import School, TeachingAssignment
    from timetable.django_workbook import export_rows_django, import_workbook_django

    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    other_school = School.objects.get(code="SOM")
    existing = TeachingAssignment.objects.filter(course__school=school).first()
    client = Client()
    with patch(
        "records.views._token_user", return_value=SimpleNamespace(role="ADMIN", school_id=school.id)
    ):
        subjects_url = "/api/v1/subjects"
        response = client.post(
            subjects_url,
            {
                "code": "NEW-SUBJECT",
                "name": "New subject",
                "subject_type": "LECTURE",
                "is_active": True,
            },
            content_type="application/json",
        )
        assert response.status_code == 201
        subject = response.json()
        assert subject["school_id"] == school.id
        assert subject["id"] in {row["id"] for row in client.get(subjects_url).json()}
        response = client.post(
            "/api/v1/assignments",
            {
                "subject_id": subject["id"],
                "course_id": existing.course_id,
                "academic_group_id": existing.academic_group_id,
                "faculty_id": existing.faculty_id,
                "sessions_per_week": 1,
                "duration_periods": 1,
                "mode": "ONLINE",
                "is_active": True,
            },
            content_type="application/json",
        )
        assert response.status_code == 201, response.json()
    with patch(
        "records.views._token_user",
        return_value=SimpleNamespace(role="ADMIN", school_id=other_school.id),
    ):
        assert subject["id"] not in {row["id"] for row in client.get(subjects_url).json()}

    rows = export_rows_django()
    new_subject = next(row for row in rows["Subjects"] if row["code"] == "NEW-SUBJECT")
    assert new_subject["school_code"] == "SOET"
    imported = import_workbook_django(workbook_bytes(build_workbook(rows)))
    assert imported.ok, imported.issues
    assert (
        next(row for row in export_rows_django()["Subjects"] if row["code"] == "NEW-SUBJECT")[
            "school_code"
        ]
        == "SOET"
    )


def test_school_constraint_lists_show_only_its_own_records(django_database):
    from types import SimpleNamespace
    from unittest.mock import patch

    from django.test import Client

    from app.data_io.workbook import build_workbook, workbook_bytes
    from records.models import Faculty, GroupBlockedSlot, Room, School, SessionLock, Unavailability
    from timetable.django_workbook import import_workbook_django

    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    faculty_ids = set(Faculty.objects.filter(school=school).values_list("id", flat=True))
    room_ids = set(Room.objects.filter(school=school).values_list("id", flat=True))
    expected = {
        "unavailability": {
            row.id
            for row in Unavailability.objects.all()
            if row.resource_id in (faculty_ids if row.resource_type == "FACULTY" else room_ids)
        },
        "group-blocked-slots": set(
            GroupBlockedSlot.objects.filter(academic_group__course__school=school).values_list(
                "id", flat=True
            )
        ),
        "session-locks": set(
            SessionLock.objects.filter(teaching_assignment__course__school=school).values_list(
                "id", flat=True
            )
        ),
    }
    with patch(
        "records.views._token_user",
        return_value=SimpleNamespace(role="COORDINATOR", school_id=school.id),
    ):
        for resource, own_ids in expected.items():
            response = Client().get(f"/api/v1/{resource}")
            assert response.status_code == 200
            assert {row["id"] for row in response.json()} == own_ids
