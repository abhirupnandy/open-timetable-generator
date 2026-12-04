from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from pydantic import BaseModel, Field

from accounts.scope import user_school_ids
from accounts.views import _token_user
from app.core.config import settings
from app.core.timetable_config import MAX_SOLVER_TIME_SECONDS, load_timetable_config
from app.export.layout import calendar_from_payload, entries_from_payload
from app.export.pdf_export import timetable_pdf
from records.models import AcademicGroup, Course, Faculty, Room, RoomAllocation

from .exports import EXPORT_FILES, GLOBAL_ONLY_FILES, render_export, scoped_result
from .models import TimetableRun
from .run_service import DjangoRunService, RunServiceError

_run_service: DjangoRunService | None = None


def _service() -> DjangoRunService:
    global _run_service
    if _run_service is None:
        _run_service = DjangoRunService()
    return _run_service


class SessionEditPayload(BaseModel):
    session_id: str
    day: str
    start_period: int = Field(gt=0)
    room: str | None = None
    faculty_code: str | None = None


def _auth(request, *, staff=False):
    user = _token_user(request)
    if user is None:
        return None, JsonResponse({"detail": "Sign in to continue"}, status=401)
    if staff and user.role not in {"ADMIN", "COORDINATOR"}:
        return None, JsonResponse(
            {"detail": "Only administrators and coordinators can do this"}, status=403
        )
    return user, None


def _payload(run: TimetableRun) -> dict:
    files = run.files_json or []
    if isinstance(files, str):
        files = json.loads(files)
    if run.result_json:
        files = [*EXPORT_FILES, *(name for name in files if name not in EXPORT_FILES)]
    return {
        "id": run.id,
        "status": run.status,
        "stage": run.stage,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "elapsed_seconds": run.elapsed_seconds,
        "max_time_seconds": run.max_time_seconds,
        "session_count": run.session_count,
        "total_weighted_penalty": run.total_weighted_penalty,
        "solver_status": run.solver_status,
        "error": run.error_summary,
        "cancel_requested": run.cancel_requested,
        "published": run.published,
        "source_run_id": run.source_run_id,
        "is_edited": run.is_edited,
        "files": files,
    }


def _school_result(user, result: dict) -> dict:
    """Limit a stored run result to the signed-in user's school."""
    if user.school_id is None:
        return result
    school_id = user.school_id
    group_codes = set(
        AcademicGroup.objects.filter(course__school_id=school_id).values_list("code", flat=True)
    )
    course_codes = set(Course.objects.filter(school_id=school_id).values_list("code", flat=True))
    faculty_rows = Faculty.objects.filter(school_id=school_id).values_list("employee_id", "name")
    faculty_codes = {code for code, _ in faculty_rows}
    faculty_names = {name for _, name in faculty_rows}
    room_rows = Room.objects.filter(school_id=school_id).values_list("code", "name")
    room_codes = {code for code, _ in room_rows}
    room_names = {name for _, name in room_rows}
    filtered = dict(result)
    filtered["entries"] = [
        entry
        for entry in result.get("entries", [])
        if (
            entry.get("group_code") in group_codes
            or entry.get("course_code") in course_codes
            or entry.get("faculty_code") in faculty_codes
            or entry.get("faculty") in faculty_names
            or entry.get("room") in room_codes
            or entry.get("room_name") in room_names
        )
    ]
    filtered["group_parents"] = {
        key: value
        for key, value in (result.get("group_parents") or {}).items()
        if key in group_codes and value in group_codes
    }
    return filtered


@csrf_exempt
def runs(request):
    if request.method == "POST":
        return start_run(request)
    user, error = _auth(request)
    if error:
        return error
    queryset = TimetableRun.objects.all()
    if user.role == "FACULTY":
        queryset = queryset.filter(status="succeeded", published=True)
    status_filter = request.GET.get("status_filter")
    if status_filter and user.role in {"ADMIN", "COORDINATOR"}:
        queryset = queryset.filter(status=status_filter)
    return JsonResponse([_payload(run) for run in queryset[:100]], safe=False)


@csrf_exempt
def run_detail(request, run_id: str):
    user, error = _auth(request)
    if error:
        return error
    run = TimetableRun.objects.filter(id=run_id).first()
    if run is None or (
        user.role == "FACULTY" and not (run.status == "succeeded" and run.published)
    ):
        return JsonResponse({"detail": "Run not found"}, status=404)
    if request.method == "DELETE":
        if user.role not in {"ADMIN", "COORDINATOR"}:
            return JsonResponse(
                {"detail": "Only administrators and coordinators can do this"}, status=403
            )
        if run.status == "running":
            return JsonResponse({"detail": "A running run cannot be deleted"}, status=409)
        try:
            _service().delete(run_id)
        except RunServiceError as exc:
            return JsonResponse({"detail": exc.detail}, status=exc.status_code)
        return HttpResponse(status=204)
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    result = run.result_json
    if isinstance(result, str):
        result = json.loads(result)
    result = _school_result(user, result or {})
    payload = _payload(run)
    payload.update({"error_detail": run.error_detail, "log": run.log or "", "result": result})
    return JsonResponse(payload)


@csrf_exempt
def edit_run(request, run_id: str):
    user, error = _auth(request, staff=True)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        data = json.loads(request.body or "{}")
        edits = [
            SessionEditPayload.model_validate(item).model_dump() for item in data.get("edits", [])
        ]
        if not edits:
            return JsonResponse({"detail": "At least one edit is required"}, status=422)
        if user.school_id is not None:
            requested_rooms = {item["room"] for item in edits if item.get("room")}
            from django.db.models import Q

            allocated = RoomAllocation.objects.filter(
                school_id=user.school_id, is_active=True
            ).values_list("room_id", flat=True)
            allowed = set(
                Room.objects.filter(
                    Q(school_id=user.school_id) | Q(is_shared=True) | Q(id__in=allocated)
                ).values_list("code", flat=True)
            )
            if not requested_rooms <= allowed:
                return JsonResponse(
                    {"detail": "One or more rooms are not allocated to your school"}, status=403
                )
        edited = _service().edit(run_id, edits)
        payload = _payload(edited)
        payload.update(
            {
                "error_detail": edited.error_detail,
                "log": edited.log or "",
                "result": edited.result_json,
            }
        )
        return JsonResponse(payload, status=201)
    except Exception as exc:
        status_code = getattr(exc, "status_code", 409)
        return JsonResponse({"detail": str(getattr(exc, "detail", exc))}, status=status_code)


def run_pdf(request, run_id: str):
    user, error = _auth(request)
    if error:
        return error
    run = TimetableRun.objects.filter(id=run_id).first()
    if run is None or run.status != "succeeded" or not run.result_json:
        return JsonResponse({"detail": "Only succeeded runs can be printed"}, status=409)
    result = run.result_json if isinstance(run.result_json, dict) else json.loads(run.result_json)
    result = _school_result(user, result)
    by = request.GET.get("by", "group")
    if by not in {"group", "faculty", "room"}:
        return JsonResponse({"detail": "by must be group, faculty, or room"}, status=422)
    entities = request.GET.getlist("entity") or None
    if user.role == "FACULTY":
        member = Faculty.objects.filter(employee_id=user.faculty_employee_id).first()
        if member is None:
            return JsonResponse({"detail": "Faculty profile not found"}, status=403)
        own = {member.employee_id, member.name}
        if by != "faculty" or (entities and not set(entities) <= own):
            return JsonResponse({"detail": "You can only print your own timetable"}, status=403)
        entities = None
        rows = [
            entry
            for entry in result.get("entries", [])
            if entry.get("faculty_code") in own or entry.get("faculty") in own
        ]
    else:
        rows = result.get("entries", [])
    pdf = timetable_pdf(
        entries_from_payload(rows),
        calendar_from_payload(result.get("calendar", {})),
        by=by,
        keys=entities,
        group_parents=result.get("group_parents") or {},
        footer=f"Run {run.id} · generated {run.started_at:%d %b %Y %H:%M} UTC",
    )
    filename = f"timetable_{by}_{run.id}.pdf"
    response = HttpResponse(pdf, content_type="application/pdf")
    disposition = "attachment" if request.GET.get("download") == "true" else "inline"
    response["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    return response


def run_file(request, run_id: str, filename: str):
    user, error = _auth(request)
    if error:
        return error
    run = TimetableRun.objects.filter(id=run_id).first()
    if run is None or (
        user.role == "FACULTY" and not (run.status == "succeeded" and run.published)
    ):
        return JsonResponse({"detail": "Run not found"}, status=404)
    if filename in EXPORT_FILES:
        # Rebuilt from the stored result so each user gets only their school.
        if not run.result_json:
            return JsonResponse({"detail": "File not found"}, status=404)
        result = (
            run.result_json if isinstance(run.result_json, dict) else json.loads(run.result_json)
        )
        content = render_export(filename, scoped_result(user, result))
        return FileResponse(BytesIO(content), as_attachment=True, filename=filename)
    if filename in GLOBAL_ONLY_FILES and user_school_ids(user) is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can download this file"}, status=403
        )
    root = Path(settings.output_dir).resolve() / "runs" / run_id
    path = (root / filename).resolve()
    if root not in path.parents or not path.is_file():
        return JsonResponse({"detail": "File not found"}, status=404)
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


def room_availability(request):
    """Return occupied slots for rooms visible to the signed-in school."""
    user, error = _auth(request)
    if error:
        return error
    run_id = request.GET.get("run_id")
    if not run_id:
        return JsonResponse({"detail": "run_id is required"}, status=422)
    run = TimetableRun.objects.filter(id=run_id, status="succeeded").first()
    if run is None or not run.result_json:
        return JsonResponse({"detail": "Succeeded run not found"}, status=404)
    result = run.result_json if isinstance(run.result_json, dict) else json.loads(run.result_json)
    rooms = Room.objects.filter(is_active=True)
    if user.school_id is not None:
        from django.db.models import Q

        allocated = RoomAllocation.objects.filter(
            school_id=user.school_id, is_active=True
        ).values_list("room_id", flat=True)
        rooms = rooms.filter(Q(school_id=user.school_id) | Q(is_shared=True) | Q(id__in=allocated))
    room_id = request.GET.get("room_id")
    if room_id:
        rooms = rooms.filter(id=room_id)
    room_map = {room.code: room for room in rooms}
    occupied = {room.id: [] for room in rooms}
    for entry in result.get("entries", []):
        room = room_map.get(entry.get("room"))
        if room is None:
            continue
        occupied[room.id].append(
            {
                "day": entry.get("day"),
                "start_period": entry.get("start_period"),
                "end_period": entry.get("end_period"),
                "subject": entry.get("subject"),
                "group": entry.get("group_code") or entry.get("group_name"),
                "faculty": entry.get("faculty"),
            }
        )
    return JsonResponse(
        {
            "run_id": run.id,
            "rooms": [
                {
                    "id": room.id,
                    "code": room.code,
                    "name": room.name,
                    "school_id": room.school_id,
                    "is_shared": room.is_shared,
                    "occupied": occupied[room.id],
                }
                for room in rooms
            ],
        }
    )


@csrf_exempt
def start_run(request):
    _, error = _auth(request, staff=True)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        data = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"detail": "Request body must be valid JSON"}, status=422)
    config = load_timetable_config()
    if data.get("max_time_seconds") is not None:
        try:
            max_time = float(data["max_time_seconds"])
        except (TypeError, ValueError):
            return JsonResponse({"detail": "max_time_seconds must be a number"}, status=422)
        if not 0 < max_time <= MAX_SOLVER_TIME_SECONDS:
            return JsonResponse(
                {
                    "detail": (
                        "max_time_seconds must be greater than 0 and no more than "
                        f"{MAX_SOLVER_TIME_SECONDS} seconds"
                    )
                },
                status=422,
            )
        config = config.model_copy(
            update={"solver": config.solver.model_copy(update={"max_time_seconds": max_time})}
        )
    try:
        run = _service().start(config)
    except RunServiceError as exc:
        return JsonResponse({"detail": exc.detail}, status=exc.status_code)
    return JsonResponse(_payload(run), status=202)


@csrf_exempt
def cancel_run(request, run_id: str):
    _, error = _auth(request, staff=True)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        run = _service().cancel(run_id)
    except RunServiceError as exc:
        return JsonResponse({"detail": exc.detail}, status=exc.status_code)
    return JsonResponse(_payload(run))


@csrf_exempt
def publish_run(request, run_id: str, publish: bool):
    _, error = _auth(request, staff=True)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        run = _service().publish(run_id, publish)
    except RunServiceError as exc:
        return JsonResponse({"detail": exc.detail}, status=exc.status_code)
    return JsonResponse(_payload(run))
