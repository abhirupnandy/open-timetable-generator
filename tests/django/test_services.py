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
