"""Data workbook: template content, new columns and lossless round trips."""

import io

import pytest
from openpyxl import load_workbook
from sqlalchemy import select, text

from app.data_io.examples import EXAMPLE_ROWS
from app.data_io.importer import _convert, import_workbook
from app.data_io.spec import SHEETS, SHEETS_BY_NAME
from app.data_io.workbook import build_workbook, export_rows, workbook_bytes
from app.db.models import Faculty
from tests.conftest import _migrated_sqlite_factory

DAYS = SHEETS_BY_NAME["Faculty"].column("allowed_days")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("WEDNESDAY, monday", ["MONDAY", "WEDNESDAY"]),
        ("Mon; Thu; mon", ["MONDAY", "THURSDAY"]),
        ("", None),
    ],
)
def test_allowed_days_parse(raw, expected):
    assert _convert(DAYS, raw) == (expected, None)


@pytest.mark.parametrize("raw", ["T", "Funday", "MO"])
def test_allowed_days_reject_unclear_values(raw):
    value, error = _convert(DAYS, raw)
    assert value is None and error


def test_template_has_every_sheet_dropdowns_and_example_rows():
    workbook = load_workbook(io.BytesIO(workbook_bytes(build_workbook(examples=True))))

    assert workbook.sheetnames == ["Instructions", *(spec.name for spec in SHEETS)]
    assignments = workbook["Assignments"]
    formulas = {v.formula1 for v in assignments.data_validations.dataValidation}
    assert "'Groups'!$A$2:$A$2000" in formulas  # group_code dropdown
    assert assignments.freeze_panes == "A2"
    assert workbook["RoomAllocations"].max_row == 2
    faculty = workbook["Faculty"]
    header = [cell.value for cell in faculty[1]]
    allowed = [row[header.index("allowed_days")] for row in faculty.iter_rows(values_only=True)]
    assert "MONDAY, TUESDAY, WEDNESDAY" in allowed


def test_example_template_survives_import_and_export(tmp_path):
    factory = _migrated_sqlite_factory(tmp_path / "a.db")
    with factory() as db:
        assert import_workbook(db, workbook_bytes(build_workbook(examples=True))).ok
        scholar = db.scalars(select(Faculty).where(Faculty.employee_id == "HUM004")).one()
        assert scholar.allowed_days == ["MONDAY", "TUESDAY", "WEDNESDAY"]
        assert db.execute(text("SELECT COUNT(*) FROM room_allocations")).scalar() == 1
        exported = workbook_bytes(build_workbook(export_rows(db)))

    copy = _migrated_sqlite_factory(tmp_path / "b.db")
    with copy() as db:
        result = import_workbook(db, exported)
        assert result.ok, result.issues
        assert result.counts["RoomAllocations"] == 1
        assert export_rows(db)["StudentMemberships"] == EXAMPLE_ROWS["StudentMemberships"]
        scholar = db.scalars(select(Faculty).where(Faculty.employee_id == "HUM004")).one()
        assert scholar.allowed_days == ["MONDAY", "TUESDAY", "WEDNESDAY"]


def test_room_cannot_be_allocated_to_its_own_school(tmp_path):
    rows = {name: list(value) for name, value in EXAMPLE_ROWS.items()}
    rows["RoomAllocations"] = [{"room_code": "T-LH01", "school_code": "SOET", "is_active": True}]
    factory = _migrated_sqlite_factory(tmp_path / "c.db")
    with factory() as db:
        result = import_workbook(db, workbook_bytes(build_workbook(rows)))
    assert not result.ok
    assert any("already belongs" in str(issue) for issue in result.issues)

