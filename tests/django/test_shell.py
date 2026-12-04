import os
import re
from unittest.mock import patch

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")

django = pytest.importorskip("django")
django.setup()

from django.test import Client  # noqa: E402

from django_project.urls import urlpatterns  # noqa: E402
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
from records.views import READ_MODELS  # noqa: E402
from timetable import views as timetable_views  # noqa: E402
from timetable.models import TimetableRun  # noqa: E402


def test_django_health_endpoint():
    response = Client().get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_django_leaves_frontend_routes_to_next():
    assert Client().get("/").status_code == 404
    assert Client().get("/timetable").status_code == 404


def test_api_docs_serve_openapi_for_all_v1_routes():
    client = Client()
    assert client.get("/docs").headers["Location"] == "/api/docs"
    docs = client.get("/api/docs")
    assert docs.status_code == 200
    assert b"SwaggerUIBundle" in docs.content
    assert b'data-schema-url="/api/openapi.json"' in docs.content

    schema = client.get("/api/openapi.json").json()
    assert schema["openapi"] == "3.1.0"
    assert schema["servers"] == [{"url": "/api/v1"}]
    expected = set()
    for pattern in urlpatterns:
        route = str(pattern.pattern)
        if not route.startswith("api/v1/"):
            continue
        path = re.sub(r"<\w+:(\w+)>", r"{\1}", route.removeprefix("api/v1"))
        if "{resource}" in path:
            expected.update(path.replace("{resource}", resource) for resource in READ_MODELS)
        else:
            expected.add(path)
    assert schema["paths"].keys() == expected
    assert schema["paths"]["/auth/login"]["post"]["security"] == []
    assert schema["components"]["securitySchemes"]["SessionCookie"]["name"] == "tt_session"
    assert client.get("/api/v1/auth/me").status_code == 401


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


@pytest.mark.parametrize("method,path", [
    ("post", "/api/v1/timetable/runs"),
    ("post", "/api/v1/timetable/runs/example/cancel"),
    ("post", "/api/v1/timetable/runs/example/publish"),
    ("post", "/api/v1/timetable/runs/example/unpublish"),
    ("delete", "/api/v1/timetable/runs/example"),
    ("put", "/api/v1/timetable/config"),
    ("post", "/api/v1/timetable/config/reset"),
    ("get", "/api/v1/users"),
    ("patch", "/api/v1/users/1"),
    ("post", "/api/v1/users/faculty-accounts"),
])
def test_institution_management_requires_global_admin(method, path):
    from types import SimpleNamespace

    school_admin = SimpleNamespace(role="ADMIN", school_id=1)
    with (
        patch("accounts.views._token_user", return_value=school_admin),
        patch("records.views._token_user", return_value=school_admin),
        patch("timetable.views._token_user", return_value=school_admin),
    ):
        assert getattr(Client(), method)(path).status_code == 403


def test_workbook_upload_uses_its_own_body_limit():
    from types import SimpleNamespace

    from django.conf import settings

    from timetable.data_views import MAX_UPLOAD_BYTES

    admin = SimpleNamespace(role="ADMIN", school_id=None)
    path = "/api/v1/data/import"
    with (
        patch("records.views._token_user", return_value=admin),
        patch("timetable.data_views.import_workbook_django") as importer,
    ):
        importer.return_value.as_dict.return_value = {"ok": True}
        workbook = bytes(settings.DATA_UPLOAD_MAX_MEMORY_SIZE + 1)
        response = Client().post(path, workbook, content_type="application/octet-stream")
        assert response.json() == {"ok": True}
        importer.assert_called_once_with(workbook)

        response = Client().post(
            path, bytes(MAX_UPLOAD_BYTES + 1), content_type="application/octet-stream"
        )
        assert response.status_code == 413
        importer.assert_called_once()
