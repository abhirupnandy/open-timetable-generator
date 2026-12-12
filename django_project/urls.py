from django.http import JsonResponse
from django.urls import path
from django.views.generic.base import RedirectView

from accounts import views as auth_views
from records import views as record_views
from timetable import config_views, data_views
from timetable import views as timetable_views

from . import docs_views


def health(request):
    return JsonResponse({"status": "ok"})


urlpatterns = [
    path("health", health, name="health"),
    path("docs", RedirectView.as_view(pattern_name="api-docs")),
    path("api/docs", docs_views.swagger_ui, name="api-docs"),
    path("api/openapi.json", docs_views.schema, name="api-openapi"),
    path("api/v1/auth/status", auth_views.status, name="auth-status"),
    path("api/v1/auth/setup", auth_views.setup, name="auth-setup"),
    path("api/v1/auth/login", auth_views.login, name="auth-login"),
    path("api/v1/auth/logout", auth_views.logout, name="auth-logout"),
    path("api/v1/auth/me", auth_views.me, name="auth-me"),
    path("api/v1/auth/password", auth_views.password, name="auth-password"),
    path("api/v1/users", auth_views.users, name="users"),
    path("api/v1/users/<int:user_id>", auth_views.user_detail, name="user-detail"),
    path("api/v1/users/directory", auth_views.account_directory, name="account-directory"),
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
    path("api/v1/data/seed", data_views.seed_data, name="data-seed"),
    path("api/v1/data/export", data_views.export_data, name="data-export"),
    path("api/v1/data/student-roster", data_views.student_roster, name="student-roster"),
    path("api/v1/data/clear", data_views.clear_data, name="data-clear"),
    path("api/v1/data/cleanup", data_views.cleanup_data, name="data-cleanup"),
    path("api/v1/schools", record_views.schools, name="schools"),
    path("api/v1/schools/<int:school_id>", record_views.school_detail, name="school-detail"),
    path("api/v1/faculty", record_views.faculty, name="faculty"),
    path("api/v1/faculty/<int:faculty_id>", record_views.faculty_detail, name="faculty-detail"),
    path(
        "api/v1/groups/<int:group_id>/students", record_views.group_students, name="group-students"
    ),
    *(
        path(
            f"api/v1/{resource}/bulk-delete",
            record_views.bulk_delete,
            {"resource": resource},
            name=f"{resource}-bulk-delete",
        )
        for resource in record_views.BULK_DELETE_MODELS
    ),
    path("api/v1/<str:resource>", record_views.resource_list, name="resource-list"),
    path(
        "api/v1/<str:resource>/<int:row_id>",
        record_views.resource_detail,
        name="resource-detail",
    ),
]
