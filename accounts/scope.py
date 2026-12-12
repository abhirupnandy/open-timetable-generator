from __future__ import annotations

from django.db.models import Q, QuerySet

from records.models import Faculty, RoomAllocation


def faculty_timetable_school(user, member: Faculty | None) -> int | None:
    if user.role != "FACULTY" or member is None or not member.is_active:
        return None
    return member.school_id if user.school_id in (None, member.school_id) else None


def user_school_ids(user) -> set[int] | None:
    """Return the user's school scope; ``None`` means unrestricted/global."""
    if user.role == "ADMIN" and user.school_id is None:
        return None
    if user.school_id:
        return {user.school_id}
    if user.role == "FACULTY" and user.faculty_employee_id:
        school_id = (
            Faculty.objects.filter(employee_id=user.faculty_employee_id)
            .values_list("school_id", flat=True)
            .first()
        )
        return {school_id} if school_id else set()
    return set()


def scoped_school_filter(user, field: str = "school_id") -> Q:
    school_ids = user_school_ids(user)
    if school_ids is None:
        return Q()
    return Q(**{f"{field}__in": school_ids})


def scope_queryset(queryset: QuerySet, user, field: str = "school_id") -> QuerySet:
    return queryset.filter(scoped_school_filter(user, field))


def room_scope_queryset(queryset: QuerySet, user) -> QuerySet:
    """A school sees its own rooms plus explicitly shared rooms."""
    school_ids = user_school_ids(user)
    if school_ids is None:
        return queryset
    allocated = RoomAllocation.objects.filter(
        school_id__in=school_ids, is_active=True
    ).values_list("room_id", flat=True)
    return queryset.filter(Q(school_id__in=school_ids) | Q(is_shared=True) | Q(id__in=allocated))
