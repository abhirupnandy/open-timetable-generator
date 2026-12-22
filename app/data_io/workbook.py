"""Write data workbooks: the blank template and exports of the current data."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from io import BytesIO

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.data_io.examples import EXAMPLE_NOTE, EXAMPLE_ROWS
from app.data_io.spec import (
    INSTRUCTIONS_SHEET,
    SHEETS,
    SHEETS_BY_NAME,
    STUDENT_ROSTER,
    Column,
    Sheet,
)
from app.db.models import (
    AcademicGroup,
    Course,
    Faculty,
    GroupBlockedSlot,
    ResourceType,
    Room,
    School,
    SessionLock,
    Student,
    StudentGroupMembership,
    Subject,
    TeachingAssignment,
    Unavailability,
)

# Palette shared with the timetable exports (app/export/excel_export.py).
NAVY = "1F4E78"
REQUIRED_FILL = PatternFill(fill_type="solid", fgColor=NAVY)
OPTIONAL_FILL = PatternFill(fill_type="solid", fgColor="5B7FA6")
EXAMPLE_FILL = PatternFill(fill_type="solid", fgColor="FFF2CC")
SOFT_FILL = PatternFill(fill_type="solid", fgColor="DDE7F0")
BAND_FILL = PatternFill(fill_type="solid", fgColor="F2F6FA")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TITLE_FONT = Font(bold=True, size=18, color="FFFFFF")
SECTION_FONT = Font(bold=True, size=13, color=NAVY)
MUTED_FONT = Font(italic=True, color="595959")
LINK_FONT = Font(color="0563C1", underline="single")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(vertical="top", wrap_text=True)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
TAB_GUIDE, TAB_REQUIRED, TAB_OPTIONAL = "BF8F00", NAVY, "8EA9C1"
AUTHOR = "Open Timetable Generator"
VALIDATION_ROWS = 2000
GUIDE_WIDTH = 6  # columns A-F of the Instructions sheet

Rows = Mapping[str, Sequence[Mapping[str, object]]]


def _kind_label(column: Column) -> str:
    if column.kind == "ref":
        return f"code from {column.ref_sheet}"
    if column.kind == "bool":
        return "TRUE / FALSE"
    if column.kind == "enum":
        return "one of the listed values"
    if column.kind == "days":
        return "days, separated by commas"
    if column.kind == "int":
        return "whole number" + (f" ≥ {column.min_value}" if column.min_value else "")
    return "text" + (f" (max {column.max_length})" if column.max_length else "")


def _cell_value(column: Column, value: object) -> object:
    """A record value as written in a cell."""

    if value is None:
        return None
    if column.kind == "bool":
        return "TRUE" if value else "FALSE"
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return value


def _example_value(spec: Sheet, column: Column) -> str:
    for row in EXAMPLE_ROWS.get(spec.name, ()):
        value = _cell_value(column, row.get(column.name))
        if value is not None:
            return str(value)
    return ""


def _column_note(column: Column) -> str:
    note = column.description or _kind_label(column)
    if column.choices and column.kind == "enum":
        note = f"{note}\nAllowed: {', '.join(column.choices)}"
    return f"Required. {note}" if column.required else f"Optional. {note}"


# ---------------------------------------------------------------------------
# Instructions sheet
# ---------------------------------------------------------------------------


def _merged_row(sheet, row: int, value: str, *, font=None, fill=None, height=None, first=1):
    cell = sheet.cell(row, first, value)
    sheet.merge_cells(start_row=row, start_column=first, end_row=row, end_column=GUIDE_WIDTH)
    cell.alignment = Alignment(vertical="center", wrap_text=True, indent=1)
    if font is not None:
        cell.font = font
    if fill is not None:
        for column in range(first, GUIDE_WIDTH + 1):
            sheet.cell(row, column).fill = fill
    if height is not None:
        sheet.row_dimensions[row].height = height
    return cell


def _table_header(sheet, row: int, headers: Sequence[str], spans: Sequence[int]) -> None:
    column = 1
    for header, span in zip(headers, spans, strict=True):
        cell = sheet.cell(row, column, header)
        cell.font = Font(bold=True, color=NAVY)
        cell.alignment = Alignment(vertical="center")
        for offset in range(span):
            sheet.cell(row, column + offset).fill = SOFT_FILL
            sheet.cell(row, column + offset).border = BORDER
        if span > 1:
            sheet.merge_cells(
                start_row=row, start_column=column, end_row=row, end_column=column + span - 1
            )
        column += span
    sheet.row_dimensions[row].height = 20


def _link(cell, sheet_name: str) -> None:
    cell.hyperlink = f"#'{sheet_name}'!A1"
    cell.font = LINK_FONT


def _write_instructions(workbook: Workbook, examples: bool) -> None:
    sheet = workbook.create_sheet(INSTRUCTIONS_SHEET)
    sheet.sheet_view.showGridLines = False
    sheet.sheet_properties.tabColor = TAB_GUIDE
    for letter, width in {"A": 26, "B": 14, "C": 24, "D": 44, "E": 58, "F": 28}.items():
        sheet.column_dimensions[letter].width = width

    _merged_row(
        sheet, 1, "Open Timetable Generator · data workbook",
        font=TITLE_FONT, fill=REQUIRED_FILL, height=38,
    )
    _merged_row(
        sheet, 2,
        "One sheet per kind of record. Fill them in, then upload the file on the "
        "Import data page.",
        font=MUTED_FONT, height=20,
    )
    row = 4
    if examples:
        _merged_row(
            sheet, row, EXAMPLE_NOTE,
            font=Font(bold=True, color="9C5700"), fill=EXAMPLE_FILL, height=34,
        )
        row += 2

    _merged_row(sheet, row, "How to fill it in", font=SECTION_FONT, height=22)
    steps = (
        "Fill in one row per record. Keep the sheet names and the header row exactly as they "
        "are.",
        "Records refer to each other by code: school code, course code, group code, faculty "
        "employee ID and room code. Database IDs are never used.",
        "Work through the tabs from left to right: Schools, Courses, Faculty, Rooms, Subjects, "
        "Groups, then Assignments. The grey tabs are optional and may stay empty.",
        "Dropdowns list the allowed values. Hover over a header, or select a cell, to see "
        "what the column holds.",
        "Upload the file on the Import data page. The whole workbook is checked first; if any "
        "row has a problem nothing changes, and every problem is listed with its sheet, row "
        "and column.",
        "A successful import REPLACES all scheduling data. Login accounts are kept.",
    )
    for number, text_line in enumerate(steps, start=1):
        row += 1
        badge = sheet.cell(row, 1, number)
        badge.font = Font(bold=True, color=NAVY, size=12)
        badge.alignment = Alignment(horizontal="right", vertical="top", indent=1)
        lines = -(-len(text_line) // 140)
        _merged_row(sheet, row, text_line, first=2, height=17 * lines + 4).alignment = Alignment(
            vertical="top", wrap_text=True
        )

    row += 2
    _merged_row(sheet, row, "Header colours", font=SECTION_FONT, height=22)
    row += 1
    sheet.cell(row, 1, "Colour key").font = MUTED_FONT
    legend = [("Required column", REQUIRED_FILL, HEADER_FONT)]
    legend.append(("Optional column", OPTIONAL_FILL, HEADER_FONT))
    if examples:
        legend.append(("Example row", EXAMPLE_FILL, Font(bold=True, color="9C5700")))
    for column, (label, fill, font) in enumerate(legend, start=3):
        cell = sheet.cell(row, column, label)
        cell.fill, cell.font, cell.alignment, cell.border = fill, font, CENTER, BORDER
    sheet.row_dimensions[row].height = 22

    row += 2
    _merged_row(sheet, row, "Sheets", font=SECTION_FONT, height=22)
    row += 1
    _table_header(sheet, row, ["Sheet", "Status", "What it holds"], [1, 1, 4])
    for index, spec in enumerate(SHEETS):
        row += 1
        name = sheet.cell(row, 1, spec.name)
        _link(name, spec.name)
        sheet.cell(row, 2, "Optional" if spec.optional else "Required")
        sheet.cell(row, 3, spec.description)
        sheet.merge_cells(start_row=row, start_column=3, end_row=row, end_column=GUIDE_WIDTH)
        for column in range(1, GUIDE_WIDTH + 1):
            cell = sheet.cell(row, column)
            cell.border = BORDER
            cell.alignment = WRAP
            if index % 2:
                cell.fill = BAND_FILL
        if not spec.optional:
            sheet.cell(row, 2).font = Font(bold=True, color=NAVY)

    for spec in SHEETS:
        row += 2
        title = _merged_row(sheet, row, spec.name, font=SECTION_FONT, height=24)
        _link(title, spec.name)
        title.font = Font(bold=True, size=13, color=NAVY, underline="single")
        row += 1
        _merged_row(sheet, row, spec.description, font=MUTED_FONT)
        row += 1
        _table_header(
            sheet, row,
            ["Column", "Required", "Type", "Allowed values", "Notes", "Example"],
            [1] * GUIDE_WIDTH,
        )
        for index, column in enumerate(spec.columns):
            row += 1
            values = (
                column.name,
                "Required" if column.required else "",
                _kind_label(column),
                ", ".join(column.choices),
                column.description,
                _example_value(spec, column),
            )
            for position, value in enumerate(values, start=1):
                cell = sheet.cell(row, position, value)
                cell.border = BORDER
                cell.alignment = WRAP
                if index % 2:
                    cell.fill = BAND_FILL
            sheet.cell(row, 1).font = Font(bold=True)
            sheet.cell(row, 2).font = Font(bold=True, color=NAVY)

    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True


# ---------------------------------------------------------------------------
# Data sheets
# ---------------------------------------------------------------------------


def _validation(column: Column, letter: str) -> DataValidation | None:
    """Dropdown / range check plus a hint shown when a cell is selected."""

    if column.kind == "enum" or column.kind == "bool":
        choices = column.choices if column.kind == "enum" else ("TRUE", "FALSE")
        validation = DataValidation(
            type="list",
            formula1='"' + ",".join(choices) + '"',
            error=f"{column.name} must be one of: {', '.join(choices)}",
        )
    elif column.kind == "int":
        validation = DataValidation(
            type="whole",
            operator="greaterThanOrEqual",
            formula1=str(column.min_value or 0),
            error=f"{column.name} must be a whole number"
            + (f" of at least {column.min_value}" if column.min_value else ""),
        )
    elif column.kind == "ref":
        target = SHEETS_BY_NAME[column.ref_sheet]
        key = get_column_letter(
            next(i for i, c in enumerate(target.columns, start=1) if c.name == target.keys[0])
        )
        # A warning, not a hard stop: the referenced sheet may be filled in
        # later, and faculty_employee_id also accepts a name.
        validation = DataValidation(
            type="list",
            formula1=f"'{target.name}'!${key}$2:${key}${VALIDATION_ROWS}",
            errorStyle="warning",
            error=f"Not a code on the {target.name} sheet (yet).",
        )
    else:
        validation = DataValidation()  # no restriction; the input hint only

    validation.allow_blank = not column.required
    validation.showErrorMessage = validation.type is not None
    validation.errorTitle = "Check this value"
    validation.showInputMessage = True
    validation.promptTitle = column.name[:32]
    validation.prompt = _column_note(column)[:255]
    validation.add(f"{letter}2:{letter}{VALIDATION_ROWS}")
    return validation


def _write_sheet(
    workbook: Workbook,
    spec: Sheet,
    rows: Sequence[Mapping[str, object]],
    *,
    highlight: bool = False,
) -> None:
    sheet = workbook.create_sheet(spec.name)
    sheet.sheet_properties.tabColor = TAB_OPTIONAL if spec.optional else TAB_REQUIRED
    sheet.append([column.name for column in spec.columns])
    sheet.row_dimensions[1].height = 30

    for index, column in enumerate(spec.columns, start=1):
        cell = sheet.cell(1, index)
        cell.fill = REQUIRED_FILL if column.required else OPTIONAL_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = BORDER
        cell.comment = Comment(_column_note(column), AUTHOR, width=320, height=120)
        letter = get_column_letter(index)
        sheet.add_data_validation(_validation(column, letter))

    widths = [len(column.name) + 4 for column in spec.columns]
    for record in rows:
        values = [_cell_value(column, record.get(column.name)) for column in spec.columns]
        sheet.append(values)
        for index, value in enumerate(values):
            widths[index] = max(widths[index], len(str(value)) + 2 if value is not None else 0)
        for cell in sheet[sheet.max_row]:
            if cell.data_type == "f":
                cell.data_type = "s"
            cell.border = BORDER
            if highlight:
                cell.fill = EXAMPLE_FILL

    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = min(max(width, 12), 48)

    if highlight and rows:
        sheet.cell(1, 1).comment = Comment(
            f"{EXAMPLE_NOTE}\n\n{_column_note(spec.columns[0])}", AUTHOR, width=320, height=150
        )

    sheet.freeze_panes = "A2"
    sheet.print_title_rows = "1:1"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    last = get_column_letter(len(spec.columns))
    sheet.auto_filter.ref = f"A1:{last}{max(sheet.max_row, 2)}"


def build_workbook(rows: Rows | None = None, *, examples: bool = False) -> Workbook:
    """Build a data workbook from ``rows`` (an export of current data).

    With ``examples`` (and no rows) it is the template, pre-filled with
    highlighted example rows; with neither it is completely blank.
    """

    highlight = examples and rows is None
    if highlight:
        rows = EXAMPLE_ROWS
    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_instructions(workbook, highlight)
    for spec in SHEETS:
        _write_sheet(workbook, spec, (rows or {}).get(spec.name, ()), highlight=highlight)
    workbook.active = 0
    return workbook


def workbook_bytes(workbook: Workbook) -> bytes:
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def student_roster_template() -> Workbook:
    workbook = Workbook()
    workbook.remove(workbook.active)
    _write_sheet(workbook, STUDENT_ROSTER, ())
    workbook[STUDENT_ROSTER.name].column_dimensions["A"].number_format = "@"
    return workbook


def export_rows(db: Session) -> dict[str, list[dict[str, object]]]:
    """Current database contents in workbook form (codes instead of IDs)."""

    def all_of(model):
        return list(db.scalars(select(model).order_by(model.id)).all())

    schools = all_of(School)
    courses = all_of(Course)
    faculty = all_of(Faculty)
    rooms = all_of(Room)
    subjects = all_of(Subject)
    groups = all_of(AcademicGroup)
    assignments = all_of(TeachingAssignment)

    school_code = {item.id: item.code for item in schools}
    course_code = {item.id: item.code for item in courses}
    faculty_code = {item.id: item.employee_id for item in faculty}
    room_code = {item.id: item.code for item in rooms}
    subject_code = {item.id: item.code for item in subjects}
    group_code = {item.id: item.code for item in groups}
    assignment_by_id = {item.id: item for item in assignments}

    def value(enum_value):
        return enum_value.value if enum_value is not None else None

    rows: dict[str, list[dict[str, object]]] = {
        "Schools": [
            {"code": item.code, "name": item.name, "is_active": item.is_active} for item in schools
        ],
        "Courses": [
            {
                "code": item.code,
                "name": item.name,
                "school_code": school_code.get(item.school_id),
                "duration_years": item.duration_years,
                "total_semesters": item.total_semesters,
                "is_active": item.is_active,
            }
            for item in courses
        ],
        "Faculty": [
            {
                "employee_id": item.employee_id,
                "name": item.name,
                "email": item.email,
                "designation": value(item.designation),
                "time_preference": value(item.time_preference),
                "preferred_day_off": value(item.preferred_day_off),
                "allowed_days": item.allowed_days or None,
                "school_code": school_code.get(item.school_id),
                "is_active": item.is_active,
            }
            for item in faculty
        ],
        "Rooms": [
            {
                "code": item.code,
                "name": item.name,
                "room_type": value(item.room_type),
                "capacity": item.capacity,
                "school_code": school_code.get(item.school_id),
                "is_shared": item.is_shared,
                "is_active": item.is_active,
            }
            for item in rooms
        ],
        "Subjects": [
            {
                "code": item.code,
                "name": item.name,
                "subject_type": value(item.subject_type),
                "school_code": school_code.get(item.school_id),
                "is_active": item.is_active,
            }
            for item in subjects
        ],
        "Groups": [
            {
                "code": item.code,
                "name": item.name,
                "group_type": value(item.group_type),
                "course_code": course_code.get(item.course_id),
                "parent_group_code": group_code.get(item.parent_group_id),
                "capacity": item.capacity,
                "is_active": item.is_active,
            }
            for item in groups
        ],
        "StudentMemberships": [
            {"enrollment_number": number, "name": name, "email": email,
             "group_code": group_code[group_id]}
            for number, name, email, group_id in db.execute(
                select(
                    Student.enrollment_number, Student.name, Student.email,
                    StudentGroupMembership.academic_group_id,
                )
                .join(StudentGroupMembership)
                .order_by(StudentGroupMembership.academic_group_id, Student.enrollment_number)
            )
        ],
        "Assignments": [
            {
                "subject_code": subject_code.get(item.subject_id),
                "group_code": group_code.get(item.academic_group_id),
                "faculty_employee_id": faculty_code.get(item.faculty_id),
                "sessions_per_week": item.sessions_per_week,
                "duration_periods": item.duration_periods,
                "mode": value(item.mode),
                "required_room_type": item.required_room_type,
                "allow_across_lunch": item.allow_across_lunch,
                "allow_during_staggered_lunch": item.allow_during_staggered_lunch,
                "is_active": item.is_active,
            }
            for item in assignments
        ],
        "Unavailability": [
            {
                "resource_type": value(item.resource_type),
                "resource_code": (
                    faculty_code.get(item.resource_id)
                    if item.resource_type == ResourceType.FACULTY
                    else room_code.get(item.resource_id)
                ),
                "day": value(item.day),
                "start_period": item.start_period,
                "end_period": item.end_period,
                "reason": item.reason,
            }
            for item in all_of(Unavailability)
        ],
        "GroupBlockedSlots": [
            {
                "group_code": group_code.get(item.academic_group_id),
                "day": value(item.day),
                "period": item.period,
                "label": item.label,
            }
            for item in all_of(GroupBlockedSlot)
        ],
        "SessionLocks": [],
        # No SQLAlchemy model maps room_allocations; read it directly.
        "RoomAllocations": [
            {
                "room_code": room_code.get(room_id),
                "school_code": school_code.get(school_id),
                "is_active": bool(is_active),
            }
            for room_id, school_id, is_active in db.execute(
                text(
                    "SELECT room_id, school_id, is_active FROM room_allocations "
                    "ORDER BY school_id, room_id"
                )
            ).all()
        ],
    }

    for item in all_of(SessionLock):
        assignment = assignment_by_id.get(item.teaching_assignment_id)
        if assignment is None:
            continue
        rows["SessionLocks"].append(
            {
                "subject_code": subject_code.get(assignment.subject_id),
                "group_code": group_code.get(assignment.academic_group_id),
                "faculty_employee_id": faculty_code.get(assignment.faculty_id),
                "session_number": item.session_number,
                "day": value(item.day),
                "start_period": item.start_period,
                "room_code": room_code.get(item.room_id),
            }
        )

    return rows
