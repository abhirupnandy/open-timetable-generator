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

from collections.abc import Callable, Mapping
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
from records.models import Course, Faculty, School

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

    school_ids = user_school_ids(user)
    if school_ids is None:
        return with_school_names(result)

    schools = dict(School.objects.filter(id__in=school_ids).values_list("code", "name"))
    school_names = set(schools.values())
    faculty_code = None
    if user.role == "FACULTY":
        faculty_code = (
            Faculty.objects.filter(employee_id=user.faculty_employee_id, is_active=True)
            .values_list("employee_id", flat=True)
            .first()
        )
        result = {**result, "scope": "faculty"}

    def visible(entry):
        school_code = entry.get("school_code")
        in_school = school_code in schools if school_code else entry.get("school") in school_names
        return in_school and (
            user.role != "FACULTY"
            or (faculty_code is not None and entry.get("faculty_code") == faculty_code)
        )

    return filter_result_entries(result, visible)


def filter_result_entries(result: Mapping, visible: Callable[[dict], bool]) -> dict:
    """Keep visible sessions and metadata used by their timetable grids."""
    entries = [entry for entry in result.get("entries") or [] if visible(entry)]
    group_parents = result.get("group_parents") or {}
    groups = {entry["group_code"] for entry in entries}
    groups.update(code for entry in entries for code in entry.get("attending_group_codes") or ())
    parents = {}
    for code in tuple(groups):
        while code in group_parents and code not in parents:
            parent = group_parents[code]
            parents[code] = parent
            if parent is None:
                break
            groups.add(parent)
            code = parent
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
