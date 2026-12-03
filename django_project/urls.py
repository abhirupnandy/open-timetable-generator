from pathlib import Path

from django.http import JsonResponse
from django.urls import path

from accounts import views as auth_views
from records import views as record_views
from timetable import config_views, data_views
from timetable import views as timetable_views


def health(request):
    return JsonResponse({"status": "ok"})


FRONTEND_DIST = Path(__file__).resolve().parents[1] / "frontend" / "dist"


def frontend(request, asset_path=""):
    """Serve the built React app while Django owns the application server."""

    requested = (FRONTEND_DIST / asset_path).resolve()
    if asset_path and FRONTEND_DIST in requested.parents and requested.is_file():
        from django.http import FileResponse

        return FileResponse(requested.open("rb"))
    index = FRONTEND_DIST / "index.html"
    if index.is_file():
        from django.http import FileResponse

        return FileResponse(index.open("rb"))
    return JsonResponse({"detail": "Frontend build not found; run npm run build"}, status=404)


urlpatterns = [
    path("health", health, name="health"),
    path("api/v1/auth/status", auth_views.status, name="auth-status"),
    path("api/v1/auth/setup", auth_views.setup, name="auth-setup"),
    path("api/v1/auth/login", auth_views.login, name="auth-login"),
    path("api/v1/auth/logout", auth_views.logout, name="auth-logout"),
    path("api/v1/auth/me", auth_views.me, name="auth-me"),
    path("api/v1/auth/password", auth_views.password, name="auth-password"),
    path("api/v1/users", auth_views.users, name="users"),
    path("api/v1/users/<int:user_id>", auth_views.user_detail, name="user-detail"),
    path("api/v1/users/faculty-accounts", auth_views.faculty_accounts, name="faculty-accounts"),
    path("api/v1/timetable/config", config_views.config, name="timetable-config"),
    path("api/v1/timetable/config/schema", config_views.schema, name="timetable-config-schema"),
    path("api/v1/timetable/config/reset", config_views.reset, name="timetable-config-reset"),
    path("api/v1/timetable/runs", timetable_views.runs, name="timetable-runs"),
    path("api/v1/rooms/availability", timetable_views.room_availability, name="room-availability"),
    path("api/v1/room-allocations", record_views.room_allocations, name="room-allocations"),
    path("api/v1/timetable/runs/start", timetable_views.start_run, name="timetable-start"),
    path(
        "api/v1/timetable/runs/<str:run_id>",
        timetable_views.run_detail,
        name="timetable-run-detail",
    ),
    path(
        "api/v1/timetable/runs/<str:run_id>/edit",
        timetable_views.edit_run,
        name="timetable-edit",
    ),
    path(
        "api/v1/timetable/runs/<str:run_id>/pdf",
        timetable_views.run_pdf,
        name="timetable-pdf",
    ),
    path(
        "api/v1/timetable/runs/<str:run_id>/files/<str:filename>",
        timetable_views.run_file,
        name="timetable-run-file",
    ),
    path(
        "api/v1/timetable/runs/<str:run_id>/cancel",
        timetable_views.cancel_run,
        name="timetable-cancel",
    ),
    path(
        "api/v1/timetable/runs/<str:run_id>/publish",
        lambda request, run_id: timetable_views.publish_run(request, run_id, True),
        name="timetable-publish",
    ),
    path(
        "api/v1/timetable/runs/<str:run_id>/unpublish",
        lambda request, run_id: timetable_views.publish_run(request, run_id, False),
        name="timetable-unpublish",
    ),
    path("api/v1/data/template", data_views.template, name="data-template"),
    path("api/v1/data/sample", data_views.sample, name="data-sample"),
    path("api/v1/data/summary", data_views.summary, name="data-summary"),
    path("api/v1/data/import", data_views.import_data, name="data-import"),
    path("api/v1/data/export", data_views.export_data, name="data-export"),
    path("api/v1/data/clear", data_views.clear_data, name="data-clear"),
    path("api/v1/schools", record_views.schools, name="schools"),
    path("api/v1/schools/<int:school_id>", record_views.school_detail, name="school-detail"),
    path("api/v1/faculty", record_views.faculty, name="faculty"),
    path("api/v1/faculty/<int:faculty_id>", record_views.faculty_detail, name="faculty-detail"),
    path("api/v1/<str:resource>", record_views.resource_list, name="resource-list"),
    path(
        "api/v1/<str:resource>/<int:row_id>",
        record_views.resource_detail,
        name="resource-detail",
    ),
    path("", frontend, name="frontend"),
    path("<path:asset_path>", frontend, name="frontend-route"),
]
