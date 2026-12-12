from __future__ import annotations

import json
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from pydantic import BaseModel, Field

from accounts.scope import room_scope_queryset, user_school_ids
from accounts.views import _token_user
from app.core.timetable_config import MAX_SOLVER_TIME_SECONDS, load_timetable_config
from app.export.layout import calendar_from_payload, entries_from_payload
from app.export.pdf_export import timetable_pdf
from records.models import Faculty, Room

from .exports import (
    EXPORT_FILES,
    GLOBAL_ONLY_FILES,
    filter_result_entries,
    render_export,
    school_faculty_result,
    scoped_result,
)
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


def _auth(request, *, staff=False, global_admin=False):
    user = _token_user(request)
    if user is None:
        return None, JsonResponse({"detail": "Sign in to continue"}, status=401)
    if global_admin and user_school_ids(user) is not None:
        return None, JsonResponse(
            {"detail": "Only the global administrator can manage institution-wide runs"},
            status=403,
        )
    if staff and user.role not in {"ADMIN", "COORDINATOR"}:
        return None, JsonResponse(
            {"detail": "Only administrators and coordinators can do this"}, status=403
        )
    return user, None


def _payload(run: TimetableRun, user) -> dict:
    files = run.files_json or []
    if isinstance(files, str):
        files = json.loads(files)
    if run.result_json:
        files = [*EXPORT_FILES, *(name for name in files if name not in EXPORT_FILES)]
    global_access = user_school_ids(user) is None
    if not global_access:
        files = [name for name in files if name in EXPORT_FILES]
    return {
        "id": run.id,
        "status": run.status,
        "stage": run.stage,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "elapsed_seconds": run.elapsed_seconds,
        "max_time_seconds": run.max_time_seconds,
        "session_count": None if user.role == "STUDENT" else run.session_count,
        "total_weighted_penalty": run.total_weighted_penalty if global_access else None,
        "solver_status": run.solver_status,
        "error": run.error_summary
        if global_access
        else ("Run failed" if run.error_summary else None),
        "cancel_requested": run.cancel_requested,
        "published": run.published,
        "source_run_id": run.source_run_id,
        "is_edited": run.is_edited,
        "files": files,
    }


def _visible_runs(user):
    runs = TimetableRun.objects.all()
    if user.role in {"FACULTY", "STUDENT"}:
        runs = runs.filter(status="succeeded", published=True)
    return runs


def _detail_payload(run, user):
    result = run.result_json
    if isinstance(result, str):
        result = json.loads(result)
    payload = _payload(run, user)
    global_access = user_school_ids(user) is None
    payload.update(
        {
            "error_detail": run.error_detail if global_access else None,
            "log": (run.log or "") if global_access else "",
            "result": scoped_result(user, result) if result else None,
        }
    )
    return payload


@csrf_exempt
def runs(request):
    if request.method == "POST":
        return start_run(request)
    user, error = _auth(request)
    if error:
        return error
    if user.role in {"ADMIN", "COORDINATOR"}:
        DjangoRunService.recover_interrupted_runs()
    queryset = _visible_runs(user)
    if request.GET.get("published") == "true":
        queryset = queryset.filter(status="succeeded", published=True)
    status_filter = request.GET.get("status_filter")
    if status_filter and user.role in {"ADMIN", "COORDINATOR"}:
        queryset = queryset.filter(status=status_filter)
    return JsonResponse([_payload(run, user) for run in queryset[:100]], safe=False)


@csrf_exempt
def run_detail(request, run_id: str):
    user, error = _auth(request, global_admin=request.method == "DELETE")
    if error:
        return error
    run = _visible_runs(user).filter(id=run_id).first()
    if run is None:
        return JsonResponse({"detail": "Run not found"}, status=404)
    if request.method == "DELETE":
        if run.status == "running":
            return JsonResponse({"detail": "A running run cannot be deleted"}, status=409)
        try:
            _service().delete(run_id)
        except RunServiceError as exc:
            return JsonResponse({"detail": exc.detail}, status=exc.status_code)
        return HttpResponse(status=204)
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if request.GET.get("scope") == "school-faculty":
        if run.status != "succeeded" or not run.published:
            return JsonResponse({"detail": "Published timetable not found"}, status=404)
        result = run.result_json
        if isinstance(result, str):
            result = json.loads(result)
        scoped = school_faculty_result(user, result or {})
        if scoped is None:
            return JsonResponse({"detail": "School faculty timetable access required"}, status=403)
        return JsonResponse({
            "id": run.id,
            "started_at": run.started_at.isoformat(),
            "result": scoped,
        })
    if run.status == "running":
        DjangoRunService.recover_interrupted_runs(run_id)
        run.refresh_from_db()
    return JsonResponse(_detail_payload(run, user))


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
        edited = _service().edit(run_id, edits, user=user)
        return JsonResponse(_detail_payload(edited, user), status=201)
    except Exception as exc:
        status_code = getattr(exc, "status_code", 409)
        return JsonResponse({"detail": str(getattr(exc, "detail", exc))}, status=status_code)


def run_pdf(request, run_id: str):
    user, error = _auth(request)
    if error:
        return error
    run = _visible_runs(user).filter(id=run_id).first()
    if run is None or run.status != "succeeded" or not run.result_json:
        return JsonResponse({"detail": "Only succeeded runs can be printed"}, status=409)
    result = run.result_json if isinstance(run.result_json, dict) else json.loads(run.result_json)
    by = request.GET.get("by", "group")
    if by not in {"group", "faculty", "room"}:
        return JsonResponse({"detail": "by must be group, faculty, or room"}, status=422)
    entities = request.GET.getlist("entity") or None
    school_view = request.GET.get("scope") == "school-faculty"
    if school_view:
        result = school_faculty_result(user, result) if run.published else None
        if result is None or by != "faculty":
            return JsonResponse({"detail": "School faculty timetable access required"}, status=403)
        visible_codes = {entry["faculty_code"] for entry in result["entries"]}
        if entities and not set(entities) <= visible_codes:
            return JsonResponse({"detail": "Faculty timetable outside your school"}, status=403)
    else:
        result = scoped_result(user, result)
    if school := request.GET.get("school"):
        if user.role != "ADMIN" or user_school_ids(user) is not None:
            return JsonResponse(
                {"detail": "Only the global administrator can filter by school"}, status=403
            )
        result = filter_result_entries(result, lambda entry: entry.get("school") == school)
    if user.role == "FACULTY" and not school_view:
        member = Faculty.objects.filter(employee_id=user.faculty_employee_id).first()
        if member is None:
            return JsonResponse({"detail": "Faculty profile not found"}, status=403)
        own = {member.employee_id, member.name}
        if by != "faculty" or (entities and not set(entities) <= own):
            return JsonResponse({"detail": "You can only print your own timetable"}, status=403)
        entities = None
    if user.role == "STUDENT" and (by != "group" or entities):
        return JsonResponse({"detail": "You can only print your own timetable"}, status=403)
    pdf = timetable_pdf(
        entries_from_payload(result.get("entries", [])),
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
    run = _visible_runs(user).filter(id=run_id).first()
    if run is None:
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
    if filename not in GLOBAL_ONLY_FILES:
        return JsonResponse({"detail": "File not found"}, status=404)
    root = Path(settings.OUTPUT_DIR).resolve() / "runs" / run_id
    path = (root / filename).resolve()
    if root not in path.parents or not path.is_file():
        return JsonResponse({"detail": "File not found"}, status=404)
    return FileResponse(path.open("rb"), as_attachment=True, filename=path.name)


def room_availability(request):
    """Return occupied slots for rooms visible to the signed-in school."""
    user, error = _auth(request)
    if error:
        return error
    if user.role == "STUDENT":
        return JsonResponse({"detail": "Room availability is unavailable to students"}, status=403)
    run_id = request.GET.get("run_id")
    if not run_id:
        return JsonResponse({"detail": "run_id is required"}, status=422)
    run = _visible_runs(user).filter(id=run_id, status="succeeded").first()
    if run is None or not run.result_json:
        return JsonResponse({"detail": "Succeeded run not found"}, status=404)
    result = run.result_json if isinstance(run.result_json, dict) else json.loads(run.result_json)
    rooms = room_scope_queryset(Room.objects.filter(is_active=True), user)
    visible_sessions = {entry["session_id"] for entry in scoped_result(user, result)["entries"]}
    room_id = request.GET.get("room_id")
    if room_id:
        rooms = rooms.filter(id=room_id)
    rooms = list(rooms)
    room_map = {room.code: room for room in rooms}
    room_names = {}
    for room in rooms:
        room_names[room.name] = room if room.name not in room_names else None
    occupied = {room.id: [] for room in rooms}
    for entry in result.get("entries", []):
        room_value = entry.get("room")
        room = room_map.get(room_value) or room_names.get(room_value)
        if room is None:
            continue
        visible = entry["session_id"] in visible_sessions
        occupied[room.id].append(
            {
                "day": entry.get("day"),
                "start_period": entry.get("start_period"),
                "end_period": entry.get("end_period"),
                "subject": entry.get("subject") if visible else None,
                "group": (entry.get("group_code") or entry.get("group_name")) if visible else None,
                "faculty": entry.get("faculty") if visible else None,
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
    user, error = _auth(request, global_admin=True)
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
        except TypeError, ValueError:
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
    return JsonResponse(_payload(run, user), status=202)


@csrf_exempt
def cancel_run(request, run_id: str):
    user, error = _auth(request, global_admin=True)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        run = _service().cancel(run_id)
    except RunServiceError as exc:
        return JsonResponse({"detail": exc.detail}, status=exc.status_code)
    return JsonResponse(_payload(run, user))


@csrf_exempt
def publish_run(request, run_id: str, publish: bool):
    user, error = _auth(request, global_admin=True)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    try:
        run = _service().publish(run_id, publish)
    except RunServiceError as exc:
        return JsonResponse({"detail": exc.detail}, status=exc.status_code)
    return JsonResponse(_payload(run, user))
