from __future__ import annotations

import json
from datetime import UTC, datetime

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt

from app.core.config import settings
from app.core.security import create_token, hash_password, read_token, verify_password
from app.domain.timetable_views import designation_label
from records.models import Faculty, School

from .models import User
from .scope import scope_queryset

COOKIE_NAME = "tt_session"


def _body(request) -> dict:
    try:
        return json.loads(request.body or "{}")
    except json.JSONDecodeError:
        return {}


def _user_payload(user: User) -> dict:
    faculty = None
    effective_school_id = user.school_id
    if user.faculty_employee_id:
        member = Faculty.objects.filter(employee_id=user.faculty_employee_id).first()
        if member:
            effective_school_id = effective_school_id or member.school_id
            faculty = {
                "employee_id": member.employee_id,
                "name": member.name,
                "designation": member.designation,
                "designation_label": designation_label(member.designation),
            }
    return {
        "id": user.id,
        "username": user.username,
        "full_name": user.full_name,
        "role": user.role,
        "faculty_employee_id": user.faculty_employee_id,
        "school_id": effective_school_id,
        "school_name": School.objects.filter(id=effective_school_id)
        .values_list("name", flat=True)
        .first()
        if effective_school_id
        else None,
        "faculty": faculty,
        "is_active": user.is_active,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def _token_user(request) -> User | None:
    header = request.headers.get("Authorization", "")
    token = (
        header[7:].strip()
        if header.lower().startswith("bearer ")
        else request.COOKIES.get(COOKIE_NAME)
    )
    parsed = read_token(token) if token else None
    if not parsed:
        return None
    user = User.objects.filter(id=parsed[0], is_active=True).first()
    if user is None or not verify_password_stamp(parsed[1], user.password_hash):
        return None
    return user


def verify_password_stamp(stamp: str, password_hash: str) -> bool:
    from app.core.security import token_matches_password

    return token_matches_password(stamp, password_hash)


def _session_response(response, user: User) -> None:
    max_age = settings.session_hours * 3600
    token = create_token(user.id, user.password_hash, max_age)
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=max_age,
        httponly=True,
        samesite="Lax",
        secure=settings.cookie_secure,
        path="/",
    )


def status(request):
    return JsonResponse({"needs_setup": not User.objects.exists()})


@csrf_exempt
def setup(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    if User.objects.exists():
        return JsonResponse({"detail": "Setup is already complete; sign in instead"}, status=409)
    data = _body(request)
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or len(password) < 8:
        return JsonResponse(
            {"detail": "Username and an 8-character password are required"}, status=422
        )
    now = datetime.now(UTC)
    user = User.objects.create(
        username=username,
        full_name=str(data.get("full_name", "")).strip(),
        password_hash=hash_password(password),
        role="ADMIN",
        is_active=True,
        last_login_at=now,
        created_at=now,
        updated_at=now,
    )
    response = JsonResponse({"user": _user_payload(user), "token": ""}, status=201)
    _session_response(response, user)
    return response


@csrf_exempt
def login(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _body(request)
    user = User.objects.filter(username__iexact=str(data.get("username", "")).strip()).first()
    if (
        user is None
        or not user.is_active
        or not verify_password(str(data.get("password", "")), user.password_hash)
    ):
        return JsonResponse({"detail": "Wrong username or password"}, status=401)
    user.last_login_at = datetime.now(UTC)
    user.save(update_fields=["last_login_at"])
    response = JsonResponse({"user": _user_payload(user), "token": ""})
    _session_response(response, user)
    return response


def me(request):
    user = _token_user(request)
    if user is None:
        return JsonResponse({"detail": "Sign in to continue"}, status=401)
    return JsonResponse(_user_payload(user))


@csrf_exempt
def logout(request):
    response = JsonResponse({}, status=204)
    response.delete_cookie(COOKIE_NAME, path="/", samesite="Lax", secure=settings.cookie_secure)
    return response


@csrf_exempt
def password(request):
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    user = _token_user(request)
    if user is None:
        return JsonResponse({"detail": "Sign in to continue"}, status=401)
    data = _body(request)
    current = str(data.get("current_password", ""))
    new = str(data.get("new_password", ""))
    if not verify_password(current, user.password_hash):
        return JsonResponse({"detail": "Current password is wrong"}, status=400)
    if len(new) < 8:
        return JsonResponse({"detail": "New password must be at least 8 characters"}, status=422)
    user.password_hash = hash_password(new)
    user.updated_at = datetime.now(UTC)
    user.save(update_fields=["password_hash", "updated_at"])
    response = JsonResponse(_user_payload(user))
    _session_response(response, user)
    return response


def _admin(request):
    user = _token_user(request)
    if user is None:
        return None, JsonResponse({"detail": "Sign in to continue"}, status=401)
    if user.role != "ADMIN":
        return None, JsonResponse({"detail": "Only administrators can do this"}, status=403)
    return user, None


def users(request):
    current, error = _admin(request)
    if error:
        return error
    if request.method == "POST":
        data = _body(request)
        required = ("username", "role")
        if any(not str(data.get(field, "")).strip() for field in required):
            return JsonResponse({"detail": "username and role are required"}, status=422)
        password_value = str(data.get("password", ""))
        if len(password_value) < 8:
            return JsonResponse({"detail": "Password must be at least 8 characters"}, status=422)
        if User.objects.filter(username__iexact=str(data["username"]).strip()).exists():
            return JsonResponse({"detail": "Username is already taken"}, status=409)
        now = datetime.now(UTC)
        school_id = data.get("school_id")
        if school_id and not School.objects.filter(id=school_id).exists():
            return JsonResponse({"detail": "School not found"}, status=404)
        if current.school_id is not None and school_id != current.school_id:
            return JsonResponse({"detail": "You can only create users for your school"}, status=403)
        user = User.objects.create(
            username=str(data["username"]).strip(),
            full_name=str(data.get("full_name", "")).strip(),
            password_hash=hash_password(password_value),
            role=str(data["role"]),
            faculty_employee_id=data.get("faculty_employee_id") or None,
            school_id=school_id or None,
            is_active=bool(data.get("is_active", True)),
            created_at=now,
            updated_at=now,
        )
        return JsonResponse(_user_payload(user), status=201)
    if request.method != "GET":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    return JsonResponse(
        [_user_payload(user) for user in scope_queryset(User.objects.all(), current)], safe=False
    )


@csrf_exempt
def user_detail(request, user_id: int):
    current, error = _admin(request)
    if error:
        return error
    user = scope_queryset(User.objects.all(), current).filter(id=user_id).first()
    if user is None:
        return JsonResponse({"detail": "User not found"}, status=404)
    if request.method == "DELETE":
        if user.id == current.id:
            return JsonResponse({"detail": "You cannot delete your own account"}, status=409)
        user.delete()
        return JsonResponse({}, status=204)
    if request.method != "PATCH":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    data = _body(request)
    if "school_id" in data:
        if data["school_id"] and not School.objects.filter(id=data["school_id"]).exists():
            return JsonResponse({"detail": "School not found"}, status=404)
        if current.school_id is not None and data["school_id"] != current.school_id:
            return JsonResponse({"detail": "You can only assign users to your school"}, status=403)
        user.school_id = data["school_id"] or None
    for field in ("username", "full_name", "role", "faculty_employee_id", "is_active"):
        if field in data:
            value = data[field].strip() if isinstance(data[field], str) else data[field]
            setattr(user, field, value)
    if data.get("password"):
        if len(str(data["password"])) < 8:
            return JsonResponse({"detail": "Password must be at least 8 characters"}, status=422)
        user.password_hash = hash_password(str(data["password"]))
    user.updated_at = datetime.now(UTC)
    user.save()
    return JsonResponse(_user_payload(user))


@csrf_exempt
def faculty_accounts(request):
    current, error = _admin(request)
    if error:
        return error
    if request.method != "POST":
        return JsonResponse({"detail": "Method not allowed"}, status=405)
    from app.core.security import generate_password

    linked = set(
        User.objects.exclude(faculty_employee_id=None).values_list("faculty_employee_id", flat=True)
    )
    now = datetime.now(UTC)
    created = []
    members = Faculty.objects.filter(is_active=True).order_by("employee_id")
    if current.school_id is not None:
        members = members.filter(school_id=current.school_id)
    for member in members:
        if (
            member.employee_id in linked
            or User.objects.filter(username=member.employee_id).exists()
        ):
            continue
        generated = generate_password()
        User.objects.create(
            username=member.employee_id,
            full_name=member.name,
            password_hash=hash_password(generated),
            role="FACULTY",
            faculty_employee_id=member.employee_id,
            school_id=member.school_id,
            is_active=True,
            created_at=now,
            updated_at=now,
        )
        created.append(
            {
                "username": member.employee_id,
                "full_name": member.name,
                "email": member.email,
                "school": member.school.name,
                "password": generated,
            }
        )
    return JsonResponse({"created": created}, status=201)
