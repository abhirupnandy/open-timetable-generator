from __future__ import annotations

import json
from datetime import UTC, datetime

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from accounts.scope import room_scope_queryset, scope_queryset, user_school_ids
from accounts.views import _token_user

from .models import (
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


def _staff(request):
    user = _token_user(request)
    if user is None:
        return None, JsonResponse({"detail": "Sign in to continue"}, status=401)
    if user.role not in {"ADMIN", "COORDINATOR"}:
        return None, JsonResponse(
            {"detail": "Only administrators and coordinators can do this"}, status=403
        )
    return user, None


def _school_payload(row: School) -> dict:
    return {
        "id": row.id,
        "code": row.code,
        "name": row.name,
        "is_active": row.is_active,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _faculty_payload(row: Faculty) -> dict:
    return {
        "id": row.id,
        "employee_id": row.employee_id,
        "name": row.name,
        "email": row.email,
        "designation": row.designation,
        "time_preference": row.time_preference,
        "preferred_day_off": row.preferred_day_off,
        "allowed_days": row.allowed_days,
        "school_id": row.school_id,
        "is_active": row.is_active,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def _body(request) -> dict:
    try:
        return json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return {}


def _not_found(model_name: str):
    return JsonResponse({"detail": f"{model_name} not found"}, status=404)


@csrf_exempt
def schools(request):
    user, error = _staff(request)
    if error:
        return error
    if request.method == "GET":
        school_ids = user_school_ids(user)
        rows = (
            School.objects.all() if school_ids is None else School.objects.filter(id__in=school_ids)
        )
        return JsonResponse([_school_payload(row) for row in rows], safe=False)
    if user.role != "ADMIN" or user.school_id is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can create schools"}, status=403
        )
    data = _body(request)
    now = datetime.now(UTC)
    if request.method == "POST":
        try:
            row = School.objects.create(
                code=str(data.get("code", "")).strip(),
                name=str(data.get("name", "")).strip(),
                is_active=bool(data.get("is_active", True)),
                created_at=now,
                updated_at=now,
            )
        except Exception as exc:  # database uniqueness errors have one public shape
            return JsonResponse({"detail": f"Could not create school: {exc}"}, status=409)
        return JsonResponse(_school_payload(row), status=201)
    return JsonResponse({"detail": "Method not allowed"}, status=405)


@csrf_exempt
def school_detail(request, school_id: int):
    user, error = _staff(request)
    if error:
        return error
    row = School.objects.filter(id=school_id).first()
    school_ids = user_school_ids(user)
    if school_ids is not None and school_id not in school_ids:
        row = None
    if row is None:
        return _not_found("School")
    if request.method == "GET":
        return JsonResponse(_school_payload(row))
    if request.method == "DELETE":
        row.delete()
        return JsonResponse({}, status=204)
    if request.method != "PATCH":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _body(request)
    for field in ("code", "name", "is_active"):
        if field in data:
            value = data[field].strip() if isinstance(data[field], str) else data[field]
            setattr(row, field, value)
    row.updated_at = datetime.now(UTC)
    row.save()
    return JsonResponse(_school_payload(row))


@csrf_exempt
def faculty(request):
    user, error = _staff(request)
    if error:
        return error
    if request.method == "GET":
        rows = scope_queryset(Faculty.objects.select_related("school").all(), user)
        school_id = request.GET.get("school_id")
        if school_id:
            rows = rows.filter(school_id=school_id)
        return JsonResponse([_faculty_payload(row) for row in rows], safe=False)
    data = _body(request)
    now = datetime.now(UTC)
    if request.method == "POST":
        school = School.objects.filter(id=data.get("school_id")).first()
        if school is None:
            return JsonResponse({"detail": "No school with the supplied school_id"}, status=404)
        school_ids = user_school_ids(user)
        if school_ids is not None and school.id not in school_ids:
            return JsonResponse({"detail": "school_id is outside your school scope"}, status=403)
        try:
            row = Faculty.objects.create(
                employee_id=str(data.get("employee_id", "")).strip(),
                name=str(data.get("name", "")).strip(),
                email=str(data.get("email", "")).strip(),
                designation=data.get("designation"),
                time_preference=data.get("time_preference", "ANY"),
                preferred_day_off=data.get("preferred_day_off"),
                allowed_days=data.get("allowed_days"),
                school=school,
                is_active=bool(data.get("is_active", True)),
                created_at=now,
                updated_at=now,
            )
        except Exception as exc:
            return JsonResponse({"detail": f"Could not create faculty: {exc}"}, status=409)
        return JsonResponse(_faculty_payload(row), status=201)
    return JsonResponse({"detail": "Method not allowed"}, status=405)


@csrf_exempt
def faculty_detail(request, faculty_id: int):
    user, error = _staff(request)
    if error:
        return error
    row = scope_queryset(Faculty.objects.all(), user).filter(id=faculty_id).first()
    if row is None:
        return _not_found("Faculty")
    if request.method == "GET":
        return JsonResponse(_faculty_payload(row))
    if request.method == "DELETE":
        row.delete()
        return JsonResponse({}, status=204)
    if request.method != "PATCH":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _body(request)
    if "school_id" in data:
        school = School.objects.filter(id=data["school_id"]).first()
        if school is None:
            return JsonResponse({"detail": "No school with the supplied school_id"}, status=404)
        row.school = school
    for field in (
        "employee_id",
        "name",
        "email",
        "designation",
        "time_preference",
        "preferred_day_off",
        "allowed_days",
        "is_active",
    ):
        if field in data:
            value = data[field].strip() if isinstance(data[field], str) else data[field]
            setattr(row, field, value)
    row.updated_at = datetime.now(UTC)
    row.save()
    return JsonResponse(_faculty_payload(row))


READ_MODELS = {
    "courses": Course,
    "rooms": Room,
    "subjects": Subject,
    "groups": AcademicGroup,
    "assignments": TeachingAssignment,
    "unavailability": Unavailability,
    "group-blocked-slots": GroupBlockedSlot,
    "session-locks": SessionLock,
}


@csrf_exempt
def room_allocations(request):
    user, error = _staff(request)
    if error:
        return error
    if user.role != "ADMIN" or user.school_id is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can manage room allocations"}, status=403
        )
    if request.method == "GET":
        rows = RoomAllocation.objects.select_related("room", "school").all()
        return JsonResponse([_row_payload(row) for row in rows], safe=False)
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _body(request)
    if (
        not Room.objects.filter(id=data.get("room_id")).exists()
        or not School.objects.filter(id=data.get("school_id")).exists()
    ):
        return JsonResponse({"detail": "A valid room_id and school_id are required"}, status=422)
    now = datetime.now(UTC)
    row = RoomAllocation.objects.create(
        room_id=data["room_id"],
        school_id=data["school_id"],
        allocated_by_user_id=user.id,
        is_active=bool(data.get("is_active", True)),
        created_at=now,
        updated_at=now,
    )
    return JsonResponse(_row_payload(row), status=201)


def _writable_fields(model):
    return {
        field.name
        for field in model._meta.concrete_fields
        if field.name not in {"id", "created_at", "updated_at"}
    }


def _normalize_data(model, data: dict) -> dict:
    allowed = _writable_fields(model)
    values = {key: value for key, value in data.items() if key in allowed}
    for field in model._meta.concrete_fields:
        if field.name in values and field.is_relation:
            values[f"{field.name}_id"] = values.pop(field.name)
    return values


def resource_list(request, resource: str):
    user, error = _staff(request)
    if error:
        return error
    model = READ_MODELS.get(resource)
    if model is None:
        return JsonResponse({"detail": "Resource not found"}, status=404)
    requested_school = request.GET.get("school_id")
    if requested_school:
        try:
            requested_school = int(requested_school)
        except ValueError:
            return JsonResponse({"detail": "school_id must be an integer"}, status=422)
        school_ids = user_school_ids(user)
        if school_ids is not None and requested_school not in school_ids:
            return JsonResponse({"detail": "School is outside your account scope"}, status=403)
    if request.method != "GET":
        if request.method != "POST":
            return JsonResponse({"detail": "Method not allowed"}, status=405)
        data = _normalize_data(model, _body(request))
        school_ids = user_school_ids(user)
        if school_ids is not None:
            target_school_id = data.get("school_id")
            if model is AcademicGroup:
                target_school_id = (
                    Course.objects.filter(id=data.get("course_id"))
                    .values_list("school_id", flat=True)
                    .first()
                )
            elif model is TeachingAssignment:
                target_school_id = (
                    Course.objects.filter(id=data.get("course_id"))
                    .values_list("school_id", flat=True)
                    .first()
                )
                group_school_id = (
                    AcademicGroup.objects.filter(id=data.get("academic_group_id"))
                    .values_list("course__school_id", flat=True)
                    .first()
                )
                faculty_school_id = (
                    Faculty.objects.filter(id=data.get("faculty_id"))
                    .values_list("school_id", flat=True)
                    .first()
                )
                if target_school_id != group_school_id or target_school_id != faculty_school_id:
                    return JsonResponse(
                        {"detail": "Course, group and faculty must belong to the same school"},
                        status=422,
                    )
            if target_school_id is not None and target_school_id not in school_ids:
                return JsonResponse(
                    {"detail": "school_id is outside your school scope"}, status=403
                )
        now = datetime.now(UTC)
        data.update(created_at=now, updated_at=now)
        try:
            row = model.objects.create(**data)
        except Exception as exc:
            return JsonResponse({"detail": f"Could not create {resource}: {exc}"}, status=409)
        return JsonResponse(_row_payload(row), status=201)
    rows = model.objects.all()
    if model is Room:
        rows = room_scope_queryset(rows, user)
        if requested_school:
            rows = rows.filter(school_id=requested_school)
    elif model is Course:
        rows = scope_queryset(rows, user)
        if requested_school:
            rows = rows.filter(school_id=requested_school)
    elif model is Faculty:
        rows = scope_queryset(rows, user)
        if requested_school:
            rows = rows.filter(school_id=requested_school)
    elif model is AcademicGroup:
        rows = scope_queryset(rows, user, "course__school_id")
        if requested_school:
            rows = rows.filter(course__school_id=requested_school)
    elif model is TeachingAssignment:
        rows = scope_queryset(rows, user, "course__school_id")
        if requested_school:
            rows = rows.filter(course__school_id=requested_school)
    elif model in {Subject}:
        rows = (
            rows.filter(teachingassignment__course__school_id__in=user_school_ids(user))
            if user_school_ids(user) is not None
            else rows
        )
    elif model is Unavailability and user_school_ids(user) is not None:
        rows = rows
    return JsonResponse([_row_payload(row) for row in rows], safe=False)


def _row_payload(row) -> dict:
    values = {}
    for field in row._meta.concrete_fields:
        value = getattr(row, field.attname)
        if hasattr(value, "isoformat"):
            value = value.isoformat()
        key = field.attname if field.is_relation else field.name
        values[key] = value
        if field.is_relation and value is not None:
            related = getattr(row, field.name, None)
            if related is not None:
                values[f"{field.name}_name"] = (
                    getattr(related, "name", None)
                    or getattr(related, "code", None)
                    or getattr(related, "employee_id", None)
                )
    return values


@csrf_exempt
def resource_detail(request, resource: str, row_id: int):
    user, error = _staff(request)
    if error:
        return error
    model = READ_MODELS.get(resource)
    if model is None:
        return JsonResponse({"detail": "Resource not found"}, status=404)
    row = model.objects.filter(id=row_id).first()
    room_is_external = (
        model is Room
        and row is not None
        and user.school_id is not None
        and row.school_id != user.school_id
    )
    if (
        row is not None
        and model is Room
        and not room_scope_queryset(Room.objects.filter(id=row_id), user).exists()
    ):
        row = None
    if (
        row is not None
        and model is Course
        and not scope_queryset(Course.objects.filter(id=row_id), user).exists()
    ):
        row = None
    if (
        row is not None
        and model is Faculty
        and not scope_queryset(Faculty.objects.filter(id=row_id), user).exists()
    ):
        row = None
    if (
        row is not None
        and model is AcademicGroup
        and not scope_queryset(
            AcademicGroup.objects.filter(id=row_id), user, "course__school_id"
        ).exists()
    ):
        row = None
    if (
        row is not None
        and model is TeachingAssignment
        and not scope_queryset(
            TeachingAssignment.objects.filter(id=row_id), user, "course__school_id"
        ).exists()
    ):
        row = None
    if row is None:
        return _not_found(resource)
    if request.method == "GET":
        return JsonResponse(_row_payload(row))
    if room_is_external:
        return JsonResponse(
            {"detail": "Rooms allocated to another school are read-only"}, status=403
        )
    if request.method == "DELETE":
        row.delete()
        return JsonResponse({}, status=204)
    if request.method != "PATCH":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    values = _normalize_data(model, _body(request))
    values["updated_at"] = datetime.now(UTC)
    for key, value in values.items():
        setattr(row, key, value)
    try:
        row.save()
    except Exception as exc:
        return JsonResponse({"detail": f"Could not update {resource}: {exc}"}, status=409)
    return JsonResponse(_row_payload(row))
