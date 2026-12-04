from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from django.db import transaction
from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt

from accounts.models import User
from app.data_io.workbook import build_workbook, workbook_bytes
from records.models import (
    AcademicGroup,
    Course,
    Faculty,
    GroupBlockedSlot,
    Room,
    RoomAllocation,
    School,
    SessionLock,
    Subject,
    TeachingAssignment,
    Unavailability,
)
from records.views import _staff

from .django_workbook import export_rows_django, import_workbook_django

SAMPLE_PATH = Path(__file__).resolve().parents[1] / "samples" / "sample_data.xlsx"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_UPLOAD_BYTES = 20 * 1024 * 1024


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
    _, error = _staff(request)
    if error:
        return error
    result = {
        "schools": School.objects.count(),
        "courses": Course.objects.count(),
        "faculty": Faculty.objects.count(),
        "rooms": Room.objects.count(),
        "subjects": Subject.objects.count(),
        "academic_groups": AcademicGroup.objects.count(),
        "teaching_assignments": TeachingAssignment.objects.count(),
        "unavailability": Unavailability.objects.count(),
        "group_blocked_slots": GroupBlockedSlot.objects.count(),
        "session_locks": SessionLock.objects.count(),
    }
    return JsonResponse(result)


@csrf_exempt
def import_data(request):
    _, error = _staff(request)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = request.body
    if not data:
        return JsonResponse({"detail": "Upload an .xlsx file as the request body"}, status=400)
    if len(data) > MAX_UPLOAD_BYTES:
        return JsonResponse({"detail": "Workbook is larger than 20 MB"}, status=413)
    result = import_workbook_django(data)
    return JsonResponse(result.as_dict())


def export_data(request):
    _, error = _staff(request)
    if error:
        return error
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    data = workbook_bytes(build_workbook(export_rows_django()))
    return _xlsx(data, f"timetable_data_{stamp}.xlsx")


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
        AcademicGroup,
        Subject,
        RoomAllocation,
        Room,
        Faculty,
        Course,
        School,
    )
    with transaction.atomic():
        # Accounts are retained, but their school FK must be cleared before
        # deleting the schools. They can be re-scoped after the next import.
        User.objects.filter(school_id__isnull=False).update(school_id=None)
        AcademicGroup.objects.update(parent_group=None)
        counts = {model._meta.db_table: model.objects.all().delete()[0] for model in models}
    return JsonResponse(counts)
