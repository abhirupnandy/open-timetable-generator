import os
from datetime import UTC, datetime

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from django.test import Client  # noqa: E402

from accounts.models import User  # noqa: E402
from app.data_io.workbook import build_workbook, workbook_bytes  # noqa: E402
from records.models import (  # noqa: E402
    AcademicGroup,
    Faculty,
    School,
    Student,
    StudentGroupMembership,
)
from timetable.django_workbook import import_workbook_django  # noqa: E402


def test_account_directory_enforces_tab_and_school_scope(django_database, monkeypatch):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    other = School.objects.get(code="SOM")
    now = datetime.now(UTC)

    def make_account(username, role, *, active=True, **links):
        return User.objects.create(
            username=username, full_name="", password_hash="", role=role,
            is_active=active, created_at=now, updated_at=now, **links,
        )

    global_admin = make_account("global", "ADMIN")
    school_admin = make_account("local-admin", "ADMIN", school_id=school.id)
    make_account("outside-admin", "ADMIN", school_id=other.id)
    coordinator = make_account("local-coordinator", "COORDINATOR", school_id=school.id)
    make_account("outside-coordinator", "COORDINATOR", school_id=other.id, active=False)
    members = [Faculty.objects.filter(school=unit).first() for unit in (school, other)]
    faculty = make_account("local-faculty", "FACULTY", faculty_employee_id=members[0].employee_id)
    make_account("outside-faculty", "FACULTY", faculty_employee_id=members[1].employee_id)
    make_account(
        "mismatched-faculty", "FACULTY", school_id=school.id,
        faculty_employee_id=members[1].employee_id,
    )
    for username, enrollment, unit in [
        ("local-student", "100", school),
        ("outside-student", "101", other),
        ("unassigned-student", "102", None),
    ]:
        student = Student.objects.create(enrollment_number=enrollment)
        make_account(username, "STUDENT", student_enrollment_number=enrollment)
        if unit:
            group = AcademicGroup.objects.filter(course__school=unit, is_active=True).first()
            StudentGroupMembership.objects.create(student=student, academic_group=group)
            if unit == school:
                extra_group = AcademicGroup.objects.filter(
                    course__school=unit, is_active=True,
                ).exclude(id=group.id).first()
                StudentGroupMembership.objects.create(student=student, academic_group=extra_group)

    viewer = None
    monkeypatch.setattr("accounts.views._token_user", lambda _request: viewer)
    client = Client()
    path = "/api/v1/users/directory"

    def usernames(category, **filters):
        response = client.get(path, {"type": category, **filters})
        assert response.status_code == 200
        names = [row["username"] for row in response.json()]
        assert len(names) == len(set(names))
        return set(names)

    assert client.get(path, {"type": "faculty"}).status_code == 401
    viewer = global_admin
    assert usernames("global-admins") == {"global"}
    assert usernames("school-admins") == {"local-admin", "outside-admin"}
    assert usernames("coordinators") == {"local-coordinator", "outside-coordinator"}
    assert usernames("faculty") == {"local-faculty", "mismatched-faculty", "outside-faculty"}
    assert usernames("students") == {"local-student", "outside-student", "unassigned-student"}
    assert usernames("coordinators", school_id=school.id) == {"local-coordinator"}
    assert usernames("coordinators", school_id=other.id, status="inactive") == {
        "outside-coordinator",
    }
    assert usernames("coordinators", school_id=other.id, status="active") == set()
    assert usernames("faculty", school_id=school.id) == {"local-faculty"}
    assert usernames("students", school_id=school.id) == {"local-student"}
    assert usernames("students", school_id=other.id) == {"outside-student"}
    assert usernames("global-admins", status="inactive") == set()
    assert client.get(path, {"type": "students", "school_id": "bad"}).status_code == 422
    assert client.get(path, {"type": "faculty", "status": "bad"}).status_code == 422
    assert client.get(path, {"type": "unknown"}).status_code == 422
    assert client.post(path, {"type": "faculty"}).status_code == 405

    viewer = school_admin
    assert client.get(path, {"type": "global-admins"}).status_code == 403
    assert usernames("school-admins") == {"local-admin"}
    assert usernames("coordinators") == {"local-coordinator"}
    assert usernames("faculty") == {"local-faculty"}
    assert usernames("students") == {"local-student"}
    assert usernames("students", school_id=school.id) == {"local-student"}
    assert client.get(path, {"type": "students", "school_id": other.id}).status_code == 403
    assert client.patch(f"/api/v1/users/{faculty.id}", {}).status_code == 403

    viewer = coordinator
    for category in ("global-admins", "school-admins", "coordinators"):
        assert client.get(path, {"type": category}).status_code == 403
    assert usernames("faculty") == {"local-faculty"}
    assert usernames("students") == {"local-student"}
    assert client.get(path, {"type": "faculty", "school_id": other.id}).status_code == 403

    for account in (faculty, User.objects.get(username="local-student")):
        viewer = account
        assert client.get(path, {"type": "faculty"}).status_code == 403
