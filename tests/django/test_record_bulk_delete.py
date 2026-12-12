import os
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import patch

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from django.test import Client  # noqa: E402

from app.data_io.workbook import build_workbook, workbook_bytes  # noqa: E402
from records.models import School, Subject  # noqa: E402
from timetable.django_workbook import import_workbook_django  # noqa: E402


def test_bulk_delete_checks_entire_selection_before_deleting(django_database):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    school = School.objects.get(code="SOET")
    now = datetime.now(UTC)
    first, second = [
        Subject.objects.create(
            code=code, name=code, subject_type="LECTURE", school=school,
            is_active=True, created_at=now, updated_at=now,
        )
        for code in ("TESTOWN1", "TESTOWN2")
    ]
    shared = Subject.objects.create(
        code="TESTSHARED", name="Shared subject", subject_type="LECTURE",
        is_active=True, created_at=now, updated_at=now,
    )
    coordinator = SimpleNamespace(role="COORDINATOR", school_id=school.id)
    client = Client()

    def remove(ids, confirm=True):
        return client.post(
            "/api/v1/subjects/bulk-delete", {"ids": ids, "confirm": confirm},
            content_type="application/json",
        )

    with patch("records.views._token_user", return_value=coordinator):
        assert remove([], confirm=True).status_code == 422
        assert remove([first.id], confirm=False).status_code == 422
        assert remove([first.id, shared.id]).status_code == 403
        assert remove([first.id, 2147483647]).status_code == 404
        assert Subject.objects.filter(id__in=[first.id, second.id, shared.id]).count() == 3
        assert remove([first.id, second.id]).status_code == 204

    assert not Subject.objects.filter(id__in=[first.id, second.id]).exists()
    assert Subject.objects.filter(id=shared.id).exists()
