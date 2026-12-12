import os
from datetime import UTC, datetime

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()


def test_student_account_can_only_read_its_published_sessions(django_database):
    from django.test import Client

    from app.data_io.workbook import build_workbook, workbook_bytes
    from records.models import AcademicGroup, School, Student, StudentGroupMembership
    from timetable.django_workbook import import_workbook_django
    from timetable.models import TimetableRun

    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    batch = AcademicGroup.objects.filter(
        course__school=school, parent_group__isnull=False
    ).first()
    parent = batch.parent_group
    student = Student.objects.create(enrollment_number="00042")
    StudentGroupMembership.objects.create(student=student, academic_group=batch)

    admin = Client()
    assert admin.post(
        "/api/v1/auth/setup",
        {"username": "admin", "password": "admin-password"},
        content_type="application/json",
    ).status_code == 201
    profile = {"username": "student", "password": "student-password", "role": "STUDENT"}
    assert admin.post("/api/v1/users", profile, content_type="application/json").status_code == 422
    response = admin.post(
        "/api/v1/users",
        {**profile, "student_enrollment_number": student.enrollment_number},
        content_type="application/json",
    )
    assert response.status_code == 201
    assert response.json()["student_enrollment_number"] == "00042"

    def entry(session_id, group, **extra):
        return {
            "session_id": session_id,
            "group_code": group,
            "school_code": school.code,
            **extra,
        }

    result = {
        "group_parents": {batch.code: parent.code, "sibling": parent.code},
        "entries": [
            entry("batch", batch.code),
            entry("parent", parent.code),
            entry("joint", "joint", attending_group_codes=[batch.code, "elsewhere"]),
            entry("sibling", "sibling"),
            entry("another-school", batch.code, school_code="SOM"),
        ],
        "score_report": {"private": True},
    }
    for run_id, published in (("published", True), ("draft", False)):
        TimetableRun.objects.create(
            id=run_id,
            status="succeeded",
            stage="done",
            started_at=datetime.now(UTC),
            elapsed_seconds=1,
            max_time_seconds=30,
            session_count=5,
            result_json=result,
            published=published,
        )

    client = Client()
    assert client.post(
        "/api/v1/auth/login",
        {"username": profile["username"], "password": profile["password"]},
        content_type="application/json",
    ).status_code == 200
    assert [run["id"] for run in client.get("/api/v1/timetable/runs").json()] == ["published"]
    assert client.get("/api/v1/timetable/runs/draft").status_code == 404
    assert client.get("/api/v1/rooms/availability", {"run_id": "published"}).status_code == 403
    assert client.get("/api/v1/users").status_code == 403
    assert client.get("/api/v1/timetable/runs/published/files/score_report.json").status_code == 403

    timetable = client.get("/api/v1/timetable/runs/published").json()
    assert [session["session_id"] for session in timetable["result"]["entries"]] == [
        "batch", "parent", "joint",
    ]
    assert "score_report" not in timetable["result"]
    assert client.get(
        "/api/v1/timetable/runs/published", {"scope": "school-faculty"}
    ).status_code == 403

    StudentGroupMembership.objects.filter(student=student).delete()
    assert not client.get("/api/v1/timetable/runs/published").json()["result"]["entries"]


def test_faculty_school_view_only_includes_active_faculty_and_courses_in_own_school(
    django_database,
):
    from django.test import Client

    from accounts.models import User
    from app.core.security import hash_password
    from app.data_io.workbook import build_workbook, workbook_bytes
    from records.models import Faculty, School
    from timetable.django_workbook import import_workbook_django
    from timetable.models import TimetableRun

    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    another_school = School.objects.get(code="SOM")
    own, colleague, inactive = list(Faculty.objects.filter(school=school)[:3])
    Faculty.objects.filter(pk=inactive.pk).update(is_active=False)
    outside = Faculty.objects.filter(school=another_school).first()
    now = datetime.now(UTC)
    User.objects.create(
        username="faculty",
        full_name=own.name,
        role="FACULTY",
        faculty_employee_id=own.employee_id,
        password_hash=hash_password("faculty-password"),
        is_active=True,
        created_at=now,
        updated_at=now,
    )

    def entry(session_id, faculty, recorded_school):
        return {
            "session_id": session_id,
            "faculty_code": faculty.employee_id,
            "faculty": faculty.name,
            "faculty_designation": faculty.designation,
            "school_code": recorded_school.code,
            "school": recorded_school.name,
            "group_code": "GROUP",
            "group_name": "Year One",
            "course_code": "CSE",
            "course_name": "Computer Science",
            "day": "MONDAY",
            "start_period": 1,
            "end_period": 1,
            "subject": "Networks",
        }

    result = {
        "calendar": {"days": ["MONDAY"], "periods": [{"number": 1}]},
        "entries": [
            entry("own", own, school),
            entry("colleague", colleague, school),
            entry("legacy-colleague", colleague, school) | {"school_code": ""},
            entry("inactive", inactive, school),
            entry("outside", outside, another_school),
            entry("outside-faculty", outside, school),
            entry("outside-course", colleague, another_school),
        ],
        "score_report": {"private": True},
    }
    for run_id, published in (("published", True), ("draft", False)):
        TimetableRun.objects.create(
            id=run_id,
            status="succeeded",
            stage="done",
            started_at=now,
            elapsed_seconds=1,
            max_time_seconds=30,
            session_count=len(result["entries"]),
            result_json=result,
            published=published,
        )

    client = Client()
    assert client.post(
        "/api/v1/auth/login",
        {"username": "faculty", "password": "faculty-password"},
        content_type="application/json",
    ).status_code == 200

    run = "/api/v1/timetable/runs/published"
    scope = {"scope": "school-faculty"}
    personal = client.get(run).json()
    assert [session["session_id"] for session in personal["result"]["entries"]] == ["own"]
    school_result = client.get(run, scope).json()["result"]
    assert [session["session_id"] for session in school_result["entries"]] == [
        "own", "colleague", "legacy-colleague",
    ]
    assert "score_report" not in school_result
    assert client.get("/api/v1/timetable/runs/draft", scope).status_code == 404

    pdf = {**scope, "by": "faculty"}
    assert client.get(f"{run}/pdf", {**pdf, "entity": outside.employee_id}).status_code == 403
    assert client.get(f"{run}/pdf", {**pdf, "by": "group"}).status_code == 403
    response = client.get(f"{run}/pdf", {**pdf, "entity": colleague.employee_id})
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF")
    assert client.get(
        f"{run}/pdf", {"by": "faculty", "entity": colleague.employee_id}
    ).status_code == 403

    Faculty.objects.filter(pk=own.pk).update(is_active=False)
    assert client.get(run, scope).status_code == 403
