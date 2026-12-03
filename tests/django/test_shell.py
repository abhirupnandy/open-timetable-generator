import os
from unittest.mock import patch

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")

django = pytest.importorskip("django")
django.setup()

from django.test import Client  # noqa: E402

from records.models import (  # noqa: E402
    AcademicGroup,
    Course,
    Faculty,
    GroupBlockedSlot,
    Room,
    School,
    SessionLock,
    Subject,
    TeachingAssignment,
    Unavailability,
)
from timetable import views as timetable_views  # noqa: E402
from timetable.models import TimetableRun  # noqa: E402


def test_django_health_endpoint():
    response = Client().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_django_serves_react_spa_when_built():
    response = Client().get("/")
    assert response.status_code == 200
    assert b"<div id=\"root\"></div>" in b"".join(response.streaming_content)


def test_django_models_use_existing_table_names():
    assert School._meta.db_table == "schools"
    assert Faculty._meta.db_table == "faculty"
    assert [model._meta.db_table for model in (
        Course,
        Room,
        Subject,
        AcademicGroup,
        TeachingAssignment,
    )] == ["courses", "rooms", "subjects", "academic_groups", "teaching_assignments"]
    assert not School._meta.managed
    assert not Faculty._meta.managed
    assert [model._meta.db_table for model in (
        Unavailability,
        GroupBlockedSlot,
        SessionLock,
        TimetableRun,
    )] == ["unavailability", "group_blocked_slots", "session_locks", "timetable_runs"]


def test_django_record_endpoints_require_authentication():
    client = Client()
    assert client.get("/api/v1/schools").status_code == 401
    assert client.get("/api/v1/faculty").status_code == 401
    assert client.get("/api/v1/courses").status_code == 401
    assert client.get("/api/v1/rooms").status_code == 401
    assert client.post("/api/v1/timetable/runs", data={}).status_code == 401
    assert client.get("/api/v1/timetable/runs/not-a-run").status_code == 401


def test_django_password_endpoint_requires_authentication():
    assert Client().post("/api/v1/auth/password", data={}).status_code == 401


@pytest.mark.parametrize("value", [0, -1, 604801, "not-a-number"])
def test_django_run_time_limit_matches_api_bounds(value):
    staff = object()
    with patch.object(timetable_views, "_auth", return_value=(staff, None)):
        response = Client().post(
            "/api/v1/timetable/runs",
            data={"max_time_seconds": value},
            content_type="application/json",
        )
    assert response.status_code == 422
