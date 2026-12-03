from __future__ import annotations

from app.domain.placement import SessionPlacement, placements_overlap


def _entries_overlap(first: dict, second: dict) -> bool:
    if first["day"] != second["day"]:
        return False
    return (
        first["start_period"] <= second["end_period"]
        and second["start_period"] <= first["end_period"]
    )


def conflicts_in_entries(entries: list[dict]) -> list[dict]:
    """Best-effort pairwise conflict check over serialized timetable entries.

    Operates directly on the ``entries`` shape stored in a run's
    ``result_json`` (day/start_period/end_period/faculty_code/group_code/
    room strings), without reconstructing ``SessionPlacement``/``Timetable``
    domain objects. Only catches double-booking of faculty, academic group
    or room; it cannot check room capacity/type, faculty/room availability
    windows, locks or workload caps since those need the original
    ``TimetableInput``, which isn't reconstructable from the stored entries
    alone.
    """

    violations: list[dict] = []
    for index, first in enumerate(entries):
        for second in entries[index + 1 :]:
            if not _entries_overlap(first, second):
                continue
            first_faculty = first.get("faculty_code") or first.get("faculty")
            second_faculty = second.get("faculty_code") or second.get("faculty")
            if first_faculty and first_faculty == second_faculty:
                violations.append(
                    {
                        "reason": "FACULTY",
                        "message": (
                            f"{first['session_id']} and {second['session_id']} both use "
                            f"faculty {first_faculty} on {first['day']}"
                        ),
                    }
                )
            if first["group_code"] == second["group_code"]:
                violations.append(
                    {
                        "reason": "ACADEMIC_GROUP",
                        "message": (
                            f"{first['session_id']} and {second['session_id']} both use "
                            f"group {first['group_code']} on {first['day']}"
                        ),
                    }
                )
            if first["room"] and first["room"] == second["room"]:
                violations.append(
                    {
                        "reason": "ROOM",
                        "message": (
                            f"{first['session_id']} and {second['session_id']} both use "
                            f"room {first['room']} on {first['day']}"
                        ),
                    }
                )
    return violations


def faculty_conflict(
    first: SessionPlacement,
    second: SessionPlacement,
) -> bool:
    """Return whether two overlapping sessions use the same faculty member."""

    return (
        first.session.faculty_id == second.session.faculty_id
        and placements_overlap(first, second)
    )


def _academic_group_ancestors(
    group_id: int,
    parent_group_ids: dict[int, int | None],
) -> set[int]:
    """Return the group and all of its ancestors."""

    ancestors: set[int] = set()
    current_group_id: int | None = group_id

    while current_group_id is not None:
        if current_group_id in ancestors:
            raise ValueError("Academic group hierarchy contains a cycle")

        ancestors.add(current_group_id)
        current_group_id = parent_group_ids.get(current_group_id)

    return ancestors


def academic_group_conflict(
    first: SessionPlacement,
    second: SessionPlacement,
    parent_group_ids: dict[int, int | None] | None = None,
) -> bool:
    """Return whether two overlapping sessions have overlapping students."""

    if not placements_overlap(first, second):
        return False

    first_group_id = first.session.academic_group_id
    second_group_id = second.session.academic_group_id

    if first_group_id == second_group_id:
        return True

    if parent_group_ids is None:
        return False

    # Students overlap when one group is the other or one of its ancestors.
    # Sibling batches share a parent but not students, so they do not
    # conflict with each other.
    return first_group_id in _academic_group_ancestors(
        second_group_id,
        parent_group_ids,
    ) or second_group_id in _academic_group_ancestors(
        first_group_id,
        parent_group_ids,
    )
