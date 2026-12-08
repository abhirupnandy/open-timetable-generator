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

# Course, year, section, student count, number of batches, optional batch capacity.
ROSTER_GROUPS = [
    ("BTECH-CSE", 1, "A", 95, 3, None),
    ("BTECH-CSE", 1, "B", 94, 3, None),
    ("BCA-SE", 1, "A", 60, 2, None),
    ("BCA-SE", 1, "B", 60, 2, None),
    ("BSC-DS", 1, "", 28, 0, None),
    ("BTECH-CSE", 2, "", 57, 2, None),
    ("BTECH-CSE", 3, "", 24, 1, 30),
    ("MCA", 1, "", 57, 2, None),
    ("MTECH", 1, "", 30, 0, None),
]
FIRST_NAMES = (
    "Aditi", "Aditya", "Ananya", "Arjun", "Avni", "Dev", "Diya", "Ishaan",
    "Ishita", "Kabir", "Kavya", "Kiran", "Meera", "Mira", "Neel", "Nidhi",
    "Rohan", "Saanvi", "Sara", "Siddharth", "Tara", "Varun", "Vihaan", "Zoya",
)
LAST_NAMES = (
    "Anand", "Basu", "Bhat", "Chandra", "Das", "Desai", "Dutta", "Ghosh",
    "Gupta", "Iyer", "Joshi", "Kapoor", "Khan", "Mehta", "Menon", "Nair",
    "Patel", "Rao", "Roy", "Sen", "Shah", "Singh",
)


def row(sheet: str, values: list) -> None:
    assert len(values) == len(COLUMNS[sheet]), sheet
    rows[sheet].append(dict(zip(COLUMNS[sheet], values, strict=True)))


def add_sample_rosters() -> None:
    serial = 0
    for course, year, section, count, batch_count, batch_capacity in ROSTER_GROUPS:
        base_code = f"{course}-Y{year}"
        group_code = f"{base_code}-{section}" if section == "B" else base_code
        group_name = f"{course} Year {year}"
        if section:
            group_name += f" Group {section}"
        row("Groups", [group_code, group_name, "GROUP", course, None, count, True])

        rosters = [(group_code, count)]
        if batch_count:
            size, remainder = divmod(count, batch_count)
            rosters = []
            for index in range(batch_count):
                code = f"{group_code}-B{index + 1}"
                batch_size = size + (index < remainder)
                row(
                    "Groups",
                    [code, f"{group_name} Batch {index + 1}", "BATCH", course, group_code,
                     batch_capacity or batch_size, True],
                )
                rosters.append((code, batch_size))

        for code, size in rosters:
            for _ in range(size):
                last, first = divmod(serial, len(FIRST_NAMES))
                name = f"{FIRST_NAMES[first]} {LAST_NAMES[last]}"
                serial += 1
                enrollment = f"DEMO{serial:04d}"
                row("StudentMemberships", [enrollment, code, name, f"{enrollment}@example.edu"])


def main() -> None:
    rows.clear()
    schools = [
        ("SOAI", "SOAI School of AI"),
        ("SCSET", "SCSET - School of Comp Sc and Engg Tech"),
        ("SOL", "School of Law SOL"),
        ("SOM", "SOM School of Management"),
    ]
    ws = "Schools"
    for code, name in schools:
        row(ws, [code, name, True])

    scheduled_courses = [
        ("BTECH-AI", "B.Tech Artificial Intelligence", "SOAI"),
        ("BSC-DS", "B.Sc. Data Science", "SOAI"),
        ("BTECH-CSE", "B.Tech Computer Science and Engineering", "SCSET"),
        ("BCA-SE", "BCA Software Engineering", "SCSET"),
        ("BALLB", "B.A. LL.B. (Hons.)", "SOL"),
        ("LLM", "LL.M. Corporate and Technology Law", "SOL"),
        ("BBA", "Bachelor of Business Administration", "SOM"),
        ("MBA", "Master of Business Administration", "SOM"),
    ]
    courses = [
        *scheduled_courses,
        ("MCA", "Master of Computer Applications", "SCSET"),
        ("MTECH", "Master of Technology", "SCSET"),
    ]
    ws = "Courses"
    for code, name, school in courses:
        duration = 2 if code in {"LLM", "MBA", "MCA", "MTECH"} else 4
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
            capacity = room_caps[typ]
            # The sample assignments include classes and labs for a 95-student section.
            if (
                school == "SCSET" and i < 2 * len(room_types)
                and typ in {"CLASSROOM", "COMPUTER_LAB"}
            ):
                capacity = 100
            row(
                ws,
                [
                    code,
                    f"{school} {typ.replace('_', ' ').title()} {i + 1}",
                    typ,
                    capacity,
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
    roster_courses = {course for course, *_ in ROSTER_GROUPS}
    for code, _, _school in scheduled_courses:
        if code not in roster_courses:
            row(ws, [f"{code}-Y1", f"{code} Year 1", "GROUP", code, None, 50, True])
    add_sample_rosters()

    ws = "Assignments"
    # Every catalogue subject has a valid teaching assignment.
    faculty_by_school = {
        school: [emp for emp, s in faculty if s == school] for school, _ in schools
    }
    course_by_school = {}
    for course, _, school in scheduled_courses:
        course_by_school.setdefault(school, []).append(course)
    for school_index, (course, _, school) in enumerate(scheduled_courses):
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
