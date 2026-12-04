"""Run downloads, rendered on request from the stored run result.

The worker writes every export to ``output/runs/<id>/`` with all schools
in it. Serving those files as they are would show a school-scoped account
other schools' timetables, so CSV and Excel downloads are rebuilt here from
``timetable_runs.result_json`` for the signed-in user:

* a global administrator gets every school, with a School column to filter on;
* any other account gets only the sessions of its own school's courses.

Runs created by a manual edit have no export files on disk; rendering from
the result gives them the same downloads.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from tempfile import TemporaryDirectory

from accounts.scope import user_school_ids
from app.export.csv_export import export_timetable_csv
from app.export.excel_export import (
    export_day_workbook,
    export_faculty_workbook,
    export_grid_workbook,
    export_master_workbook,
)
from app.export.layout import calendar_from_payload, entries_from_payload
from app.optimisation.score_report import summary_sheet_rows
from records.models import Course, Faculty

# Downloads rebuilt per user, in the order the UI lists them.
EXPORT_FILES = (
    "timetable_master.xlsx",
    "timetable_master.csv",
    "timetable_by_day.xlsx",
    "timetable_by_faculty.xlsx",
    "grid_by_group.xlsx",
    "grid_by_faculty.xlsx",
    "grid_by_room.xlsx",
)

# Whole-institution files (penalties, input data) for global administrators only.
GLOBAL_ONLY_FILES = frozenset({"score_report.json", "input_snapshot.json", "config_snapshot.json"})


def with_school_names(result: Mapping) -> dict:
    """Return a copy of ``result`` whose entries all carry ``school``.

    Runs from before entries stored their school get it from the course,
    or failing that the faculty member.
    """

    entries = result.get("entries") or []
    if all(entry.get("school") for entry in entries):
        return dict(result)
    by_course = dict(Course.objects.values_list("code", "school__name"))
    by_faculty = dict(Faculty.objects.values_list("employee_id", "school__name"))
    filled = [
        {
            **entry,
            "school": entry.get("school")
            or by_course.get(entry.get("course_code"))
            or by_faculty.get(entry.get("faculty_code"))
            or "",
        }
        for entry in entries
    ]
    return {**result, "entries": filled}


def scoped_result(user, result: Mapping) -> dict:
    """``result`` limited to the sessions the user may download.

    A session belongs to the school that owns its course. Group hierarchy
    and group-specific blocked slots are cut down to the remaining groups,
    and the score report (whole-institution penalties) is dropped.
    """

    result = with_school_names(result)
    school_ids = user_school_ids(user)
    if school_ids is None:
        return result

    own_courses = set(
        Course.objects.filter(school_id__in=school_ids).values_list("code", flat=True)
    )
    if user.role == "FACULTY":
        member = Faculty.objects.filter(
            employee_id=user.faculty_employee_id, is_active=True
        ).first()
        entries = [
            entry
            for entry in result.get("entries") or []
            if member is not None and entry.get("faculty_code") == member.employee_id
        ]
        result = {**result, "entries": entries, "scope": "faculty"}
    return limit_to_courses(result, own_courses)


def limit_to_courses(result: Mapping, course_codes: set[str]) -> dict:
    """Keep only sessions of ``course_codes``; drop the score report."""

    entries = [
        entry for entry in result.get("entries") or [] if entry.get("course_code") in course_codes
    ]
    groups = {entry["group_code"] for entry in entries}
    parents = {
        code: parent
        for code, parent in (result.get("group_parents") or {}).items()
        if code in groups
    }
    # Keep parent/batch links inside the school so grids still show what
    # each group's students attend.
    groups |= {parent for parent in parents.values() if parent}
    calendar = dict(result.get("calendar") or {})
    calendar["group_blocked_slots"] = [
        block
        for block in calendar.get("group_blocked_slots") or []
        if block.get("group_code") in groups
    ]
    scoped = {**result, "entries": entries, "group_parents": parents, "calendar": calendar}
    for field in ("score_report", "diagnostics"):
        scoped.pop(field, None)
    if validation := scoped.get("validation"):
        scoped["validation"] = {
            "is_valid": validation["is_valid"],
            "conflicts": 0,
            "violations": [],
        }
    return scoped


def render_export(name: str, result: Mapping) -> bytes:
    """Build one of ``EXPORT_FILES`` from a (scoped) run result."""

    if name not in EXPORT_FILES:
        raise ValueError(f"Unknown export {name!r}")

    entries = entries_from_payload(result.get("entries") or [])
    calendar = calendar_from_payload(result.get("calendar") or {})
    parents = result.get("group_parents") or {}
    report = result.get("score_report")

    with TemporaryDirectory() as directory:
        path = Path(directory) / name
        if name == "timetable_master.csv":
            export_timetable_csv(entries, path)
        elif name == "timetable_master.xlsx":
            export_master_workbook(
                entries,
                path,
                summary_rows=summary_sheet_rows(report) if report else None,
                calendar=calendar,
            )
        elif name == "timetable_by_day.xlsx":
            export_day_workbook(entries, path, calendar=calendar)
        elif name == "timetable_by_faculty.xlsx":
            export_faculty_workbook(entries, path, calendar=calendar)
        else:
            by = name.removeprefix("grid_by_").removesuffix(".xlsx")
            export_grid_workbook(entries, path, by=by, group_parents=parents, calendar=calendar)
        return path.read_bytes()
