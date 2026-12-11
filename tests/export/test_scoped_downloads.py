"""Per-user run downloads: school filtering and the School column."""

import csv
import io
import os

import pytest
from openpyxl import load_workbook

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from timetable.exports import EXPORT_FILES, filter_result_entries, render_export  # noqa: E402


def _entry(session_id, course, group, school, faculty, day="MONDAY", start=1):
    return {
        "session_id": session_id,
        "day": day,
        "start_period": start,
        "end_period": start,
        "subject": f"{course} subject",
        "course_code": course,
        "course_name": course,
        "group_code": group,
        "group_name": group,
        "faculty": f"Faculty {faculty}",
        "faculty_code": faculty,
        "faculty_designation": "PROFESSOR",
        "room": f"{school}-R1",
        "school": school,
    }


RESULT = {
    "entries": [
        _entry("s1", "CSE", "CSE-Y1", "SCSET", "E1"),
        _entry("s2", "CSE", "CSE-Y1-B1", "SCSET", "E1", start=2),
        _entry("s3", "MBA", "MBA-Y1", "SOM", "M1", day="TUESDAY"),
    ],
    "group_parents": {"CSE-Y1": None, "CSE-Y1-B1": "CSE-Y1", "MBA-Y1": None},
    "calendar": {
        "days": ["MONDAY", "TUESDAY"],
        "periods": [{"number": n, "start": None, "end": None} for n in (1, 2, 3)],
        "lunch_after_period": None,
        "blocked_slots": [],
        "group_blocked_slots": [
            {"group_code": "CSE-Y1", "day": "TUESDAY", "period": 3, "label": "Sports"},
            {"group_code": "MBA-Y1", "day": "MONDAY", "period": 3, "label": "Seminar"},
        ],
    },
    "score_report": {"status": "OPTIMAL"},
}


def _rows(content: bytes, sheet: str) -> list[tuple]:
    worksheet = load_workbook(io.BytesIO(content))[sheet]
    return [row for row in worksheet.iter_rows(min_row=4, values_only=True) if any(row)]


def test_filter_result_entries_keeps_only_the_school():
    scoped = filter_result_entries(RESULT, lambda entry: entry["course_code"] == "CSE")

    assert [entry["session_id"] for entry in scoped["entries"]] == ["s1", "s2"]
    assert scoped["group_parents"] == {"CSE-Y1": None, "CSE-Y1-B1": "CSE-Y1"}
    assert [block["group_code"] for block in scoped["calendar"]["group_blocked_slots"]] == [
        "CSE-Y1"
    ]
    assert "score_report" not in scoped
    assert "score_report" in RESULT  # the stored result is not modified


def test_global_master_workbook_has_school_column_and_every_school():
    content = render_export("timetable_master.xlsx", {**RESULT, "score_report": None})
    rows = _rows(content, "Timetable")

    assert rows[0][0] == "School"
    assert {row[0] for row in rows[1:]} == {"SCSET", "SOM"}
    load = _rows(content, "Faculty load")
    assert load[0][:2] == ("School", "Employee ID")


def test_scoped_downloads_contain_no_other_school():
    scoped = filter_result_entries(RESULT, lambda entry: entry["course_code"] == "CSE")

    for name in EXPORT_FILES:
        content = render_export(name, scoped)
        if name.endswith(".csv"):
            text = content.decode()
            assert "SOM" not in text and "MBA" not in text
            assert {row["School"] for row in csv.DictReader(io.StringIO(text))} == {"SCSET"}
            continue
        workbook = load_workbook(io.BytesIO(content))
        assert "Summary" not in workbook.sheetnames
        for worksheet in workbook.worksheets:
            for row in worksheet.iter_rows(values_only=True):
                for value in row:
                    assert "MBA" not in str(value or ""), (name, worksheet.title)
                    assert "SOM" not in str(value or ""), (name, worksheet.title)


def test_unknown_export_is_rejected():
    with pytest.raises(ValueError):
        render_export("../../etc/passwd", RESULT)


def test_filtered_grid_retains_intermediate_group_without_sessions():
    from app.export.layout import related_codes

    result = {
        "entries": [{"group_code": "year"}, {"group_code": "batch"}],
        "group_parents": {"year": None, "section": "year", "batch": "section"},
        "calendar": {"group_blocked_slots": [{"group_code": "section"}]},
    }
    scoped = filter_result_entries(result, lambda entry: True)
    assert related_codes("batch", scoped["group_parents"]) == {"year", "section", "batch"}
    assert scoped["calendar"]["group_blocked_slots"] == [{"group_code": "section"}]


def test_joint_class_in_scoped_group_workbook():
    joint = _entry("joint", "CSE", "JOINT", "SCSET", "E1", start=3)
    joint["subject"] = "Joint class"
    joint["attending_group_codes"] = ["CSE-Y1", "ECE-Y1"]
    result = {
        **RESULT,
        "entries": [*RESULT["entries"], joint],
        "group_parents": {**RESULT["group_parents"], "JOINT": None, "ECE-Y1": None},
    }
    scoped = filter_result_entries(result, lambda entry: entry["school"] == "SCSET")

    assert "ECE-Y1" in scoped["group_parents"]
    assert "MBA-Y1" not in scoped["group_parents"]
    grid = load_workbook(io.BytesIO(render_export("grid_by_group.xlsx", scoped)))
    for code in ("CSE-Y1", "CSE-Y1-B1", "ECE-Y1", "JOINT"):
        assert any(
            "Joint class" in str(value)
            for row in grid[code].iter_rows(values_only=True)
            for value in row
        )
    master = render_export("timetable_master.csv", scoped).decode()
    assert sum(row["Session ID"] == "joint" for row in csv.DictReader(io.StringIO(master))) == 1
