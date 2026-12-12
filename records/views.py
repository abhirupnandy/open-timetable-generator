from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from accounts.scope import room_scope_queryset, scope_queryset, user_school_ids
from accounts.views import _token_user
from timetable.cleanup import CleanupError, CleanupOptions, cleanup_scheduling_data
from timetable.django_workbook import lock_scheduling_data

from .models import (
    AcademicGroup,
    Course,
    Faculty,
    GroupBlockedSlot,
    Room,
    RoomAllocation,
    School,
    SessionLock,
    Student,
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
        data = json.loads(request.body or "{}")
        return data if isinstance(data, dict) else {}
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
        except (IntegrityError, TypeError, ValueError):
            return JsonResponse(
                {"detail": "Could not create a school with those values"}, status=409
            )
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
    if school_ids is not None:
        return JsonResponse(
            {"detail": "Only the global administrator can change schools"}, status=403
        )
    if request.method == "DELETE":
        try:
            cleanup_scheduling_data(CleanupOptions(mode="schools", ids=[row.id], confirm=True))
        except CleanupError as exc:
            return JsonResponse({"detail": str(exc)}, status=409)
        return JsonResponse({}, status=204)
    if request.method != "PATCH":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _body(request)
    for field in ("code", "name", "is_active"):
        if field in data:
            value = data[field].strip() if isinstance(data[field], str) else data[field]
            setattr(row, field, value)
    row.updated_at = datetime.now(UTC)
    try:
        row.save()
    except IntegrityError:
        return JsonResponse({"detail": "Could not update the school with those values"}, status=409)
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
        except (IntegrityError, TypeError, ValueError):
            return JsonResponse(
                {"detail": "Could not create faculty with those values"}, status=409
            )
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
        school_ids = user_school_ids(user)
        if school_ids is not None and school.id not in school_ids:
            return _outside_scope("School")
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
    try:
        row.save()
    except IntegrityError:
        return JsonResponse({"detail": "Could not update faculty with those values"}, status=409)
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

BULK_DELETE_MODELS = {
    "schools": School,
    "courses": Course,
    "groups": AcademicGroup,
    "subjects": Subject,
    "faculty": Faculty,
    "rooms": Room,
    "assignments": TeachingAssignment,
}


class BulkDeleteOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    ids: list[Annotated[int, Field(gt=0, le=2147483647)]] = Field(min_length=1)
    confirm: bool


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


_SCHOOL_FIELDS = {
    Course: "school_id",
    AcademicGroup: "course__school_id",
    TeachingAssignment: "course__school_id",
    GroupBlockedSlot: "academic_group__course__school_id",
    SessionLock: "teaching_assignment__course__school_id",
}


def _outside_scope(resource: str) -> JsonResponse:
    return JsonResponse({"detail": f"{resource} is outside your school scope"}, status=403)


def _normalize_data(model, data: dict) -> dict:
    values = {}
    for field in model._meta.concrete_fields:
        if field.name in {"id", "created_at", "updated_at"}:
            continue
        if field.attname in data:
            values[field.attname] = data[field.attname]
        elif field.name in data:
            values[field.attname] = data[field.name]
    return values


def _resource_rows(model, user, requested_school=None):
    rows = model.objects.all()
    school_ids = user_school_ids(user)
    if model is Room:
        rows = room_scope_queryset(rows, user)
        return rows.filter(school_id=requested_school) if requested_school else rows
    if requested_school is not None:
        school_ids = {requested_school}
    if school_ids is None:
        return rows
    if model is Subject:
        return rows.filter(Q(school_id__in=school_ids) | Q(school_id__isnull=True))
    if model is Unavailability:
        faculty = Faculty.objects.filter(school_id__in=school_ids).values("id")
        rooms = Room.objects.filter(school_id__in=school_ids).values("id")
        return rows.filter(
            Q(resource_type="FACULTY", resource_id__in=faculty)
            | Q(resource_type="ROOM", resource_id__in=rooms)
        )
    return rows.filter(**{f"{_SCHOOL_FIELDS[model]}__in": school_ids})


def _foreign_key_error(resource: str) -> JsonResponse:
    return JsonResponse({"detail": f"A valid {resource} is required"}, status=422)


def _validate_resource(model, values, user, row=None):
    school_ids = user_school_ids(user)

    def value(field):
        return values.get(field, getattr(row, field, None))

    def valid_school(school_id, name):
        if school_ids is not None and school_id not in school_ids:
            return _outside_scope(name)
        return None

    if model is Room:
        if school_ids is not None:
            return _outside_scope("Room management")
    elif model is Course:
        school_id = value("school_id")
        if error := valid_school(school_id, "Course"):
            return error
        if (
            row is not None
            and school_id != row.school_id
            and TeachingAssignment.objects.filter(
                course_id=row.id, subject__school_id__isnull=False
            )
            .exclude(subject__school_id=school_id)
            .exists()
        ):
            return _foreign_key_error("course school compatible with its owned subjects")
    elif model is Subject:
        if school_ids is not None:
            if row is None and values.get("school_id") is None and len(school_ids) == 1:
                values["school_id"] = next(iter(school_ids))
            if row is not None and row.school_id not in school_ids:
                return _outside_scope("Subject management")
            if error := valid_school(value("school_id"), "Subject"):
                return error
        school_id = value("school_id")
        if row is not None and school_id is not None and school_id != row.school_id:
            if (
                TeachingAssignment.objects.filter(subject_id=row.id)
                .exclude(course__school_id=school_id)
                .exists()
            ):
                return _foreign_key_error("subject school compatible with its assignments")
    elif model in {AcademicGroup, TeachingAssignment}:
        course = Course.objects.filter(pk=value("course_id")).first()
        if course is None:
            return _foreign_key_error("course")
        if error := valid_school(course.school_id, "Course"):
            return error
        if model is AcademicGroup:
            if (
                row is not None
                and row.course_id != course.id
                and (
                    row.child_groups.exists()
                    or TeachingAssignment.objects.filter(academic_group_id=row.id).exists()
                )
            ):
                return JsonResponse(
                    {"detail": "A group with batches or assignments cannot change courses"},
                    status=422,
                )
            parent_id = value("parent_group_id")
            seen = {row.id} if row is not None else set()
            while parent_id is not None:
                parent = AcademicGroup.objects.filter(pk=parent_id, course_id=course.id).first()
                if parent is None:
                    return _foreign_key_error("parent group in the same course")
                if parent.id in seen:
                    return JsonResponse({"detail": "Group hierarchy contains a cycle"}, status=422)
                seen.add(parent.id)
                parent_id = parent.parent_group_id
        else:
            if not AcademicGroup.objects.filter(
                pk=value("academic_group_id"), course_id=course.id
            ).exists():
                return _foreign_key_error("group in the same course")
            faculty = Faculty.objects.filter(pk=value("faculty_id")).first()
            if faculty is None:
                return _foreign_key_error("faculty member")
            if error := valid_school(faculty.school_id, "Faculty member"):
                return error
            if (
                not Subject.objects.filter(pk=value("subject_id"))
                .filter(Q(school_id__isnull=True) | Q(school_id=course.school_id))
                .exists()
            ):
                return _foreign_key_error("shared subject or subject in the course's school")
    elif model is GroupBlockedSlot:
        group = (
            AcademicGroup.objects.filter(pk=value("academic_group_id"))
            .select_related("course")
            .first()
        )
        if group is None:
            return _foreign_key_error("group")
        return valid_school(group.course.school_id, "Group")
    elif model is SessionLock:
        assignment = (
            TeachingAssignment.objects.filter(pk=value("teaching_assignment_id"))
            .select_related("course")
            .first()
        )
        if assignment is None:
            return _foreign_key_error("teaching assignment")
        if error := valid_school(assignment.course.school_id, "Teaching assignment"):
            return error
        room_id = value("room_id")
        if room_id is not None:
            course_school = assignment.course.school_id
            allocated = RoomAllocation.objects.filter(
                school_id=course_school, is_active=True
            ).values("room_id")
            if (
                not Room.objects.filter(pk=room_id)
                .filter(Q(school_id=course_school) | Q(is_shared=True) | Q(id__in=allocated))
                .exists()
            ):
                return _foreign_key_error("room available to the course's school")
    elif model is Unavailability:
        resource_model = {"FACULTY": Faculty, "ROOM": Room}.get(value("resource_type"))
        if resource_model is None:
            return _foreign_key_error("faculty member or room")
        resources = resource_model.objects.select_for_update()
        resource = resources.filter(pk=value("resource_id")).first()
        if resource is None:
            return _foreign_key_error("faculty or room resource")
        return valid_school(resource.school_id, "Resource")
    return None


@csrf_exempt
def resource_list(request, resource: str):
    user, error = _staff(request)
    if error:
        return error
    model = READ_MODELS.get(resource)
    if model is None:
        return JsonResponse({"detail": "Resource not found"}, status=404)
    if request.method == "GET":
        requested_school = request.GET.get("school_id")
        if requested_school:
            try:
                requested_school = int(requested_school)
            except ValueError:
                return JsonResponse({"detail": "school_id must be an integer"}, status=422)
            school_ids = user_school_ids(user)
            if school_ids is not None and requested_school not in school_ids:
                return _outside_scope("School")
        rows = _resource_rows(model, user, requested_school or None)
        return JsonResponse([_row_payload(row) for row in rows], safe=False)
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _normalize_data(model, _body(request))
    try:
        with transaction.atomic():
            if error := _validate_resource(model, data, user):
                return error
            now = datetime.now(UTC)
            row = model.objects.create(**data, created_at=now, updated_at=now)
    except TypeError, ValueError, IntegrityError:
        return JsonResponse(
            {"detail": f"Could not create {resource} with those values"}, status=409
        )
    return JsonResponse(_row_payload(row), status=201)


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
def group_students(request, group_id: int):
    user, error = _staff(request)
    if error:
        return error
    groups = scope_queryset(AcademicGroup.objects.all(), user, "course__school_id")
    if request.method == "GET":
        group = groups.filter(pk=group_id).first()
        if group is None:
            return _not_found("Group")
        codes = list(
            group.students.order_by("enrollment_number").values_list("enrollment_number", flat=True)
        )
        return JsonResponse({"student_codes": codes})
    if request.method != "PUT":
        return JsonResponse({"detail": "Method not allowed"}, status=405)

    codes = _body(request).get("student_codes")
    if not isinstance(codes, list) or any(
        not isinstance(code, str) or not 1 <= len(code.strip()) <= 50
        or not code.strip().isprintable()
        for code in codes
    ):
        return JsonResponse(
            {"detail": "student_codes must be a list of codes of 1 to 50 characters"}, status=422
        )
    codes = sorted({code.strip() for code in codes})
    with transaction.atomic():
        group = groups.select_for_update().filter(pk=group_id).first()
        if group is None:
            return _not_found("Group")
        students = Student.objects.all()
        school_ids = user_school_ids(user)
        if school_ids is not None:
            students = students.filter(groups__course__school_id__in=school_ids).distinct()
        students = students.in_bulk(codes, field_name="enrollment_number")
        if len(students) != len(codes):
            return JsonResponse(
                {"detail": "Import the student records before linking them"}, status=422
            )
        group.students.set(students.values())
    return JsonResponse({"student_codes": codes})


def _delete_rooms(user, ids: set[int]):
    if user.role != "ADMIN":
        return JsonResponse(
            {"detail": "Administrator access is required to delete rooms"}, status=403
        )
    try:
        with transaction.atomic():
            lock_scheduling_data()
            rooms = room_scope_queryset(Room.objects.all(), user).filter(id__in=ids)
            locked = {room.id: room for room in rooms.order_by("id").select_for_update()}
            if locked.keys() != ids:
                return _not_found("Room" if len(ids) == 1 else "Selected room")
            if user.school_id is not None and any(
                room.school_id != user.school_id for room in locked.values()
            ):
                return _outside_scope("Room ownership")

            allocated = RoomAllocation.objects.filter(room_id__in=ids).values_list(
                "room_id", flat=True
            ).first()
            if allocated is not None:
                return JsonResponse(
                    {"detail": f"Remove school allocations for room {locked[allocated].code}"},
                    status=409,
                )
            locked_room = SessionLock.objects.filter(room_id__in=ids).values_list(
                "room_id", flat=True
            ).first()
            if locked_room is not None:
                return JsonResponse(
                    {"detail": f"Remove session locks for room {locked[locked_room].code}"},
                    status=409,
                )

            rooms.delete()
            Unavailability.objects.filter(resource_type="ROOM", resource_id__in=ids).delete()
    except IntegrityError:
        return JsonResponse({"detail": "Room is still in use"}, status=409)
    return JsonResponse({}, status=204)


@csrf_exempt
def bulk_delete(request, resource: str):
    user, error = _staff(request)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    model = BULK_DELETE_MODELS.get(resource)
    if model is None:
        return _not_found("Record type")
    try:
        options = BulkDeleteOptions.model_validate_json(request.body)
    except ValidationError:
        return JsonResponse({"detail": "Select records and confirm deletion"}, status=422)
    if not options.confirm:
        return JsonResponse({"detail": "Select records and confirm deletion"}, status=422)

    ids = set(options.ids)
    if model is Room:
        return _delete_rooms(user, ids)
    school_ids = user_school_ids(user)
    if model is School:
        if school_ids is not None:
            return _outside_scope("School management")
        try:
            cleanup_scheduling_data(CleanupOptions(mode="schools", ids=list(ids), confirm=True))
        except CleanupError as exc:
            return JsonResponse({"detail": str(exc)}, status=409)
        except IntegrityError:
            return JsonResponse({"detail": "A selected school is still in use"}, status=409)
        return JsonResponse({}, status=204)

    try:
        with transaction.atomic():
            lock_scheduling_data()
            visible = (
                scope_queryset(Faculty.objects.all(), user)
                if model is Faculty else _resource_rows(model, user)
            )
            selected = visible.filter(id__in=ids)
            rows = list(selected.order_by("id").select_for_update())
            if len(rows) != len(ids):
                return _not_found("Selected record")
            if model is Subject and school_ids is not None and any(
                row.school_id not in school_ids for row in rows
            ):
                return _outside_scope("Subject management")
            selected.delete()
            if model is Faculty:
                Unavailability.objects.filter(resource_type="FACULTY", resource_id__in=ids).delete()
    except IntegrityError:
        return JsonResponse({"detail": "A selected record is still in use"}, status=409)
    return JsonResponse({}, status=204)


@csrf_exempt
def resource_detail(request, resource: str, row_id: int):
    user, error = _staff(request)
    if error:
        return error
    model = READ_MODELS.get(resource)
    if model is None:
        return JsonResponse({"detail": "Resource not found"}, status=404)
    if model is Room and request.method == "DELETE":
        return _delete_rooms(user, {row_id})
    row = _resource_rows(model, user).filter(id=row_id).first()
    if row is None:
        return _not_found(resource)
    if request.method == "GET":
        return JsonResponse(_row_payload(row))
    school_ids = user_school_ids(user)
    if school_ids is not None and (
        model is Room or (model is Subject and row.school_id not in school_ids)
    ):
        return _outside_scope(f"{resource.capitalize()} management")
    if request.method == "DELETE":
        try:
            row.delete()
        except IntegrityError:
            return JsonResponse({"detail": f"{resource.capitalize()} is still in use"}, status=409)
        return JsonResponse({}, status=204)
    if request.method != "PATCH":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    values = _normalize_data(model, _body(request))
    try:
        with transaction.atomic():
            if error := _validate_resource(model, values, user, row):
                return error
            values["updated_at"] = datetime.now(UTC)
            for key, value in values.items():
                setattr(row, key, value)
            row.save(update_fields=values.keys())
    except TypeError, ValueError, IntegrityError:
        return JsonResponse(
            {"detail": f"Could not update {resource} with those values"}, status=409
        )
    return JsonResponse(_row_payload(row))
