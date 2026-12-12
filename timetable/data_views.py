from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from pydantic import ValidationError

from accounts.models import User
from accounts.scope import room_scope_queryset, scope_queryset, user_school_ids
from app.data_io.importer import ImportIssue, ImportResult
from app.data_io.seed import SeedOptions, seed_rows
from app.data_io.workbook import build_workbook, student_roster_template, workbook_bytes
from records.models import (
    AcademicGroup,
    Course,
    Faculty,
    GroupBlockedSlot,
    Room,
    RoomAllocation,
    School,
    SessionLock,
    Student,
    StudentGroupMembership,
    Subject,
    TeachingAssignment,
    Unavailability,
)
from records.views import _staff

from .cleanup import CleanupError, CleanupOptions, cleanup_scheduling_data
from .django_workbook import export_rows_django, import_workbook_django, lock_scheduling_data
from .student_rosters import StudentRosterForm, import_student_roster

SAMPLE_PATH = Path(__file__).resolve().parents[1] / "samples" / "sample_data.xlsx"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024


def _global_staff(request):
    user, error = _staff(request)
    if error:
        return error
    if user_school_ids(user) is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can manage workbooks"}, status=403
        )
    return None


def _xlsx(data: bytes, filename: str) -> HttpResponse:
    response = HttpResponse(data, content_type=XLSX)
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def template(request):
    _, error = _staff(request)
    if error:
        return error
    blank = request.GET.get("blank", "false").lower() == "true"
    return _xlsx(
        workbook_bytes(build_workbook(examples=not blank)),
        "timetable_data_template.xlsx",
    )


def sample(request):
    _, error = _staff(request)
    if error:
        return error
    if not SAMPLE_PATH.exists():
        return JsonResponse({"detail": "Sample workbook is not available"}, status=404)
    return FileResponse(
        SAMPLE_PATH.open("rb"), content_type=XLSX, filename="timetable_data_sample.xlsx"
    )


def summary(request):
    user, error = _staff(request)
    if error:
        return error
    school_ids = user_school_ids(user)
    schools = School.objects.all()
    if school_ids is not None:
        schools = schools.filter(id__in=school_ids)
    faculty = scope_queryset(Faculty.objects.all(), user)
    rooms = room_scope_queryset(Room.objects.all(), user)
    assignments = scope_queryset(TeachingAssignment.objects.all(), user, "course__school_id")
    subjects = Subject.objects.all()
    if school_ids is not None:
        subjects = subjects.filter(Q(school_id__in=school_ids) | Q(school_id__isnull=True))
    result = {
        "schools": schools.count(),
        "courses": scope_queryset(Course.objects.all(), user).count(),
        "faculty": faculty.count(),
        "rooms": rooms.count(),
        "subjects": subjects.count(),
        "academic_groups": scope_queryset(
            AcademicGroup.objects.all(), user, "course__school_id"
        ).count(),
        "students": scope_queryset(
            StudentGroupMembership.objects.all(), user, "academic_group__course__school_id"
        ).values("student_id").distinct().count(),
        "teaching_assignments": assignments.count(),
        "unavailability": Unavailability.objects.filter(
            Q(resource_type="FACULTY", resource_id__in=faculty.values("id"))
            | Q(resource_type="ROOM", resource_id__in=rooms.values("id"))
        ).count(),
        "group_blocked_slots": scope_queryset(
            GroupBlockedSlot.objects.all(), user, "academic_group__course__school_id"
        ).count(),
        "session_locks": scope_queryset(
            SessionLock.objects.all(), user, "teaching_assignment__course__school_id"
        ).count(),
    }
    return JsonResponse(result)


@csrf_exempt
def import_data(request):
    error = _global_staff(request)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = request.read(MAX_UPLOAD_BYTES + 1)
    if not data:
        return JsonResponse({"detail": "Upload an .xlsx file as the request body"}, status=400)
    if len(data) > MAX_UPLOAD_BYTES:
        return JsonResponse({"detail": "Workbook is larger than 20 MB"}, status=413)
    result = import_workbook_django(data)
    return JsonResponse(result.as_dict())


@csrf_exempt
def seed_data(request):
    error = _global_staff(request)
    if error:
        return error
    if request.method == "GET":
        return JsonResponse(SeedOptions.model_json_schema())
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        options = SeedOptions.model_validate_json(request.body)
    except ValidationError as exc:
        fields = SeedOptions.model_fields
        issues = [
            ImportIssue(
                "Sample data",
                None,
                fields[item["loc"][0]].title if item["loc"] and item["loc"][0] in fields else None,
                item["msg"],
            )
            for item in exc.errors(include_input=False)
        ]
        return JsonResponse(ImportResult(ok=False, issues=issues).as_dict())

    workbook = workbook_bytes(build_workbook(seed_rows(options)))
    return JsonResponse(import_workbook_django(workbook, replace=False).as_dict())


def export_data(request):
    error = _global_staff(request)
    if error:
        return error
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    data = workbook_bytes(build_workbook(export_rows_django()))
    return _xlsx(data, f"timetable_data_{stamp}.xlsx")


@csrf_exempt
def student_roster(request):
    error = _global_staff(request)
    if error:
        return error
    if request.method == "GET":
        return _xlsx(workbook_bytes(student_roster_template()), "student_roster_template.xlsx")
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    form = StudentRosterForm(request.POST, request.FILES)
    if not form.is_valid():
        result = ImportResult(ok=False, issues=[
            ImportIssue("(import)", None, field, message)
            for field, errors in form.errors.items()
            for message in errors
        ])
        return JsonResponse(result.as_dict())
    workbook = form.cleaned_data["workbook"]
    if workbook.size > MAX_UPLOAD_BYTES:
        return JsonResponse({"detail": "Workbook is larger than 20 MB"}, status=413)
    result = import_student_roster(workbook.read(), form.cleaned_data)
    return JsonResponse(result.as_dict())


@csrf_exempt
def cleanup_data(request):
    error = _global_staff(request)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        options = CleanupOptions.model_validate_json(request.body)
    except ValidationError:
        return JsonResponse({"detail": "Choose a cleanup scope and confirm deletion."}, status=422)
    try:
        return JsonResponse(cleanup_scheduling_data(options))
    except CleanupError as exc:
        return JsonResponse({"detail": str(exc)}, status=409)


@csrf_exempt
def clear_data(request):
    user, error = _staff(request)
    if error:
        return error
    if user.role != "ADMIN" or user.school_id is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can clear all data"}, status=403
        )
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    models = (
        SessionLock,
        GroupBlockedSlot,
        Unavailability,
        TeachingAssignment,
        StudentGroupMembership,
        Student,
        AcademicGroup,
        Subject,
        RoomAllocation,
        Faculty,
        Course,
    )
    with transaction.atomic():
        lock_scheduling_data()
        AcademicGroup.objects.update(parent_group=None)
        counts = {model._meta.db_table: model.objects.all().delete()[0] for model in models}
        scopes = User.objects.filter(school_id__isnull=False).values("school_id")
        counts["schools"] = School.objects.exclude(id__in=scopes).delete()[0]
    return JsonResponse(counts)
