"""Generate the realistic multi-school sample workbook.

Run from the repository root: ``uv run python scripts/generate_sample_data.py``.
The workbook is written by ``app.data_io.workbook.build_workbook``, so it has
exactly the template's sheets, columns, styling and dropdowns.
"""

import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.data_io.workbook import build_workbook  # noqa: E402

OUT = ROOT / "samples" / "sample_data.xlsx"

# Column order of the positional rows below.
COLUMNS = {
    "Schools": ("code", "name", "is_active"),
    "Courses": ("code", "name", "school_code", "duration_years", "total_semesters", "is_active"),
    "Faculty": (
        "employee_id",
        "name",
        "email",
        "designation",
        "time_preference",
        "preferred_day_off",
        "school_code",
        "is_active",
    ),
    "Rooms": ("code", "name", "room_type", "capacity", "school_code", "is_shared", "is_active"),
    "Subjects": ("code", "name", "subject_type", "is_active", "school_code"),
    "Groups": (
        "code",
        "name",
        "group_type",
        "course_code",
        "parent_group_code",
        "capacity",
        "is_active",
    ),
    "StudentMemberships": ("enrollment_number", "group_code", "name", "email"),
    "Assignments": (
        "subject_code",
        "group_code",
        "faculty_employee_id",
        "sessions_per_week",
        "duration_periods",
        "mode",
        "required_room_type",
        "allow_across_lunch",
        "is_active",
    ),
}

rows: dict[str, list[dict]] = defaultdict(list)


def row(sheet: str, values: list) -> None:
    assert len(values) == len(COLUMNS[sheet]), sheet
    rows[sheet].append(dict(zip(COLUMNS[sheet], values, strict=True)))


def main() -> None:
    schools = [
        ("SOAI", "SOAI School of AI"),
        ("SCSET", "SCSET - School of Comp Sc and Engg Tech"),
        ("SOL", "School of Law SOL"),
        ("SOM", "SOM School of Management"),
    ]
    ws = "Schools"
    for code, name in schools:
        row(ws, [code, name, True])

    courses = [
        ("BTECH-AI", "B.Tech Artificial Intelligence", "SOAI"),
        ("BSC-DS", "B.Sc. Data Science", "SOAI"),
        ("BTECH-CSE", "B.Tech Computer Science and Engineering", "SCSET"),
        ("BCA-SE", "BCA Software Engineering", "SCSET"),
        ("BALLB", "B.A. LL.B. (Hons.)", "SOL"),
        ("LLM", "LL.M. Corporate and Technology Law", "SOL"),
        ("BBA", "Bachelor of Business Administration", "SOM"),
        ("MBA", "Master of Business Administration", "SOM"),
    ]
    ws = "Courses"
    for code, name, school in courses:
        duration = 2 if code in {"LLM", "MBA"} else 4
        row(ws, [code, name, school, duration, duration * 2, True])

    faculty_counts = [("SOAI", 8), ("SCSET", 30), ("SOL", 6), ("SOM", 6)]
    ws = "Faculty"
    faculty = []
    serial = 1
    for school, count in faculty_counts:
        for i in range(count):
            emp = f"{school}-F{serial:03d}"
            faculty.append((emp, school))
            designation = (
                "PROFESSOR" if i == 0 else "ASSOCIATE_PROFESSOR" if i < 3 else "ASSISTANT_PROFESSOR"
            )
            row(
                ws,
                [
                    emp,
                    f"{school} Faculty {i + 1}",
                    f"{emp.lower()}@university.example",
                    designation,
                    "ANY",
                    None,
                    school,
                    True,
                ],
            )
            serial += 1

    room_types = ["LECTURE_HALL", "COMPUTER_LAB", "SPECIAL_LAB", "CLASSROOM"]
    room_caps = {"LECTURE_HALL": 180, "COMPUTER_LAB": 60, "SPECIAL_LAB": 60, "CLASSROOM": 50}
    ws = "Rooms"
    for school, _ in schools:
        for i in range(25):
            typ = room_types[i % len(room_types)]
            code = f"{school}-R{i + 1:02d}"
            row(
                ws,
                [
                    code,
                    f"{school} {typ.replace('_', ' ').title()} {i + 1}",
                    typ,
                    room_caps[typ],
                    school,
                    False,
                    True,
                ],
            )

    ws = "Subjects"
    subject_types = ["LECTURE", "LECTURE", "TUTORIAL", "LAB"]
    for i in range(100):
        school = schools[i // 25][0]
        number = i % 25 + 1
        typ = subject_types[i % len(subject_types)]
        row(ws, [f"{school}-SUB{number:02d}", f"{school} Subject {number:02d}", typ, True, school])

    ws = "Groups"
    for code, _, _school in courses:
        group = f"{code}-Y1"
        row(ws, [group, f"{code} Year 1", "GROUP", code, None, 50, True])

    for number, group, name in (
        ("DEMO1001", "BTECH-AI-Y1", "Mira Anand"),
        ("DEMO1002", "BTECH-AI-Y1", "Kiran Rao"),
        ("DEMO1003", "BTECH-CSE-Y1", "Tara Sen"),
    ):
        row("StudentMemberships", [number, group, name, f"{number}@example.edu"])

    ws = "Assignments"
    # Every catalogue subject has a valid teaching assignment.
    faculty_by_school = {
        school: [emp for emp, s in faculty if s == school] for school, _ in schools
    }
    course_by_school = {}
    for course, _, school in courses:
        course_by_school.setdefault(school, []).append(course)
    for school_index, (course, _, school) in enumerate(courses):
        school_subjects = [
            n for n in range(25) if n // 13 == course_by_school[school].index(course)
        ]
        # Start the rotation with an associate professor to keep the
        # professor within the nine-hour cap in the six-faculty schools.
        faculty_members = faculty_by_school[school]
        for n in school_subjects:
            subject = f"{school}-SUB{n + 1:02d}"
            typ = subject_types[(school_index * 25 + n) % len(subject_types)]
            room_type = "COMPUTER_LAB" if typ == "LAB" else "CLASSROOM"
            if n % 8 == 0:
                room_type = "LECTURE_HALL"
            row(
                ws,
                [
                    subject,
                    f"{course}-Y1",
                    faculty_members[(n + 1) % len(faculty_members)],
                    2 if typ != "LAB" else 1,
                    1 if typ != "LAB" else 2,
                    "IN_PERSON",
                    room_type,
                    False,
                    True,
                ],
            )

    build_workbook(rows).save(OUT)
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
