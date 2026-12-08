"""Detailed, internally consistent example workbook data.

The examples intentionally exercise multiple schools, courses, groups, rooms,
faculty designations and every optional constraint-input sheet.
"""

from __future__ import annotations

EXAMPLE_NOTE = (
    "Yellow rows are EXAMPLES that show what goes in each column. "
    "Overwrite or delete them before importing your own data."
)


def _build_examples() -> dict[str, list[dict[str, object]]]:
    schools = [
        ("SOET", "School of Engineering and Technology"),
        ("SOM", "School of Management"),
        ("SOH", "School of Humanities"),
    ]
    rows: dict[str, list[dict[str, object]]] = {
        name: []
        for name in (
            "Schools",
            "Courses",
            "Faculty",
            "Rooms",
            "Subjects",
            "Groups",
            "StudentMemberships",
            "Assignments",
            "Unavailability",
            "GroupBlockedSlots",
            "SessionLocks",
            "RoomAllocations",
        )
    }
    rows["Schools"] = [{"code": code, "name": name, "is_active": True} for code, name in schools]

    courses = [
        ("CSE", "B.Tech Computer Science", "SOET", 4, 8),
        ("ECE", "B.Tech Electronics", "SOET", 4, 8),
        ("MBA", "Master of Business Administration", "SOM", 2, 4),
        ("BBA", "Bachelor of Business Administration", "SOM", 3, 6),
        ("ENG", "Bachelor of English Literature", "SOH", 3, 6),
        ("PSY", "Bachelor of Psychology", "SOH", 3, 6),
    ]
    rows["Courses"] = [
        {
            "code": code,
            "name": name,
            "school_code": school,
            "duration_years": years,
            "total_semesters": semesters,
            "is_active": True,
        }
        for code, name, school, years, semesters in courses
    ]

    faculty = [
        ("ENG001", "Dr. Meera Iyer", "PROFESSOR", "SOET", "ANY", None),
        ("ENG002", "Dr. Rohan Verma", "ASSOCIATE_PROFESSOR", "SOET", "MORNING", "FRIDAY"),
        ("ENG003", "Ms. Kavya Rao", "ASSISTANT_PROFESSOR", "SOET", "AFTERNOON", None),
        ("ENG004", "Arjun Menon", "PHD_SCHOLAR", "SOET", "ANY", None),
        ("MGT001", "Dr. Ananya Sen", "PROFESSOR", "SOM", "ANY", "WEDNESDAY"),
        ("MGT002", "Prof. Vikram Shah", "ASSOCIATE_PROFESSOR", "SOM", "MORNING", None),
        ("MGT003", "Ms. Nisha Kapoor", "ASSISTANT_PROFESSOR", "SOM", "AFTERNOON", None),
        ("MGT004", "Rahul Das", "PHD_SCHOLAR", "SOM", "ANY", None),
        ("HUM001", "Dr. Leela Thomas", "PROFESSOR", "SOH", "ANY", "MONDAY"),
        ("HUM002", "Dr. Omar Khan", "ASSOCIATE_PROFESSOR", "SOH", "MORNING", None),
        ("HUM003", "Ms. Tara Bose", "ASSISTANT_PROFESSOR", "SOH", "AFTERNOON", None),
        ("HUM004", "Ishaan Roy", "PHD_SCHOLAR", "SOH", "ANY", None),
    ]
    rows["Faculty"] = [
        {
            "employee_id": employee,
            "name": name,
            "email": f"{employee.lower()}@example.edu",
            "designation": designation,
            "time_preference": preference,
            "preferred_day_off": day_off,
            # A PhD scholar who only teaches early in the week.
            "allowed_days": ["MONDAY", "TUESDAY", "WEDNESDAY"] if employee == "HUM004" else None,
            "school_code": school,
            "is_active": True,
        }
        for employee, name, designation, school, preference, day_off in faculty
    ]

    room_types = [
        ("LH", "LECTURE_HALL", 120),
        ("CR", "CLASSROOM", 60),
        ("LAB", "COMPUTER_LAB", 35),
        ("SP", "SPECIAL_LAB", 35),
    ]
    for school, _ in schools:
        prefix = school[-1]
        for index, (kind, room_type, capacity) in enumerate(room_types, start=1):
            rows["Rooms"].append(
                {
                    "code": f"{prefix}-{kind}{index:02d}",
                    "name": f"{school} {kind} room {index}",
                    "room_type": room_type,
                    "capacity": capacity,
                    "school_code": school,
                    "is_shared": kind == "LH" and school == "SOET",
                    "is_active": True,
                }
            )

    subjects = [
        ("CS", "Programming and Data Structures", "LECTURE"),
        ("CSL", "Programming Lab", "LAB"),
        ("EC", "Digital Electronics", "LECTURE"),
        ("ECL", "Electronics Lab", "LAB"),
        ("MG", "Principles of Management", "LECTURE"),
        ("MGT", "Management Tutorial", "TUTORIAL"),
        ("MK", "Marketing Management", "LECTURE"),
        ("EN", "English Literature", "LECTURE"),
        ("ENT", "Literary Analysis Tutorial", "TUTORIAL"),
        ("PS", "Foundations of Psychology", "LECTURE"),
        ("PSL", "Psychology Methods Lab", "LAB"),
        ("ST", "Statistics for Social Science", "LECTURE"),
    ]
    rows["Subjects"] = [
        {"code": code, "name": name, "subject_type": kind, "is_active": True}
        for code, name, kind in subjects
    ]

    course_faculty = {
        "CSE": "ENG001",
        "ECE": "ENG002",
        "MBA": "MGT001",
        "BBA": "MGT002",
        "ENG": "HUM001",
        "PSY": "HUM002",
    }
    course_subjects = {
        "CSE": ("CS", "CSL"),
        "ECE": ("EC", "ECL"),
        "MBA": ("MG", "MK"),
        "BBA": ("MG", "MGT"),
        "ENG": ("EN", "ENT"),
        "PSY": ("PS", "PSL"),
    }
    for course, *_ in courses:
        group = f"{course}-Y1-A"
        rows["Groups"].append(
            {
                "code": group,
                "name": f"{course} Year 1 Section A",
                "group_type": "GROUP",
                "course_code": course,
                "parent_group_code": None,
                "capacity": 50,
                "is_active": True,
            }
        )
        batch1, batch2 = f"{group}-B1", f"{group}-B2"
        for batch in (batch1, batch2):
            rows["Groups"].append(
                {
                    "code": batch,
                    "name": f"{batch} practical batch",
                    "group_type": "BATCH",
                    "course_code": course,
                    "parent_group_code": group,
                    "capacity": 25,
                    "is_active": True,
                }
            )
        lecture, practical = course_subjects[course]
        teacher = course_faculty[course]
        rows["Assignments"].extend(
            [
                {
                    "subject_code": lecture,
                    "group_code": group,
                    "faculty_employee_id": teacher,
                    "sessions_per_week": 3,
                    "duration_periods": 1,
                    "mode": "IN_PERSON",
                    "required_room_type": "CLASSROOM",
                },
                {
                    "subject_code": practical,
                    "group_code": batch1,
                    "faculty_employee_id": teacher,
                    "sessions_per_week": 1,
                    "duration_periods": 2,
                    "mode": "IN_PERSON",
                    "required_room_type": "COMPUTER_LAB"
                    if practical.endswith("L")
                    else "CLASSROOM",
                },
                {
                    "subject_code": practical,
                    "group_code": batch2,
                    "faculty_employee_id": teacher,
                    "sessions_per_week": 1,
                    "duration_periods": 2,
                    "mode": "IN_PERSON",
                    "required_room_type": "COMPUTER_LAB"
                    if practical.endswith("L")
                    else "CLASSROOM",
                },
            ]
        )

    rows["Unavailability"] = [
        {
            "resource_type": "FACULTY",
            "resource_code": "ENG002",
            "day": "MONDAY",
            "start_period": 1,
            "end_period": 2,
            "reason": "Department meeting",
        },
        {
            "resource_type": "FACULTY",
            "resource_code": "MGT002",
            "day": "FRIDAY",
            "start_period": 5,
            "end_period": 8,
            "reason": "Executive programme",
        },
        {
            "resource_type": "ROOM",
            "resource_code": "T-LH01",
            "day": "FRIDAY",
            "start_period": 5,
            "end_period": 8,
            "reason": "Shared room booking",
        },
        {
            "resource_type": "ROOM",
            "resource_code": "M-LAB03",
            "day": "WEDNESDAY",
            "start_period": 1,
            "end_period": 2,
            "reason": "Maintenance",
        },
    ]
    rows["StudentMemberships"] = [
        {"enrollment_number": number, "group_code": group, "name": name,
         "email": f"{number}@example.edu"}
        for number, group, name in (
            ("DEMO0001", "CSE-Y1-A", "Mira Anand"),
            ("DEMO0001", "CSE-Y1-A-B1", "Mira Anand"),
            ("DEMO0002", "CSE-Y1-A-B2", "Kiran Rao"),
        )
    ]
    rows["GroupBlockedSlots"] = [
        {"group_code": "CSE-Y1-A", "day": "WEDNESDAY", "period": 7, "label": "Sports"},
        {"group_code": "MBA-Y1-A", "day": "THURSDAY", "period": 6, "label": "Leadership seminar"},
        {"group_code": "ENG-Y1-A", "day": "FRIDAY", "period": 7, "label": "Literary society"},
    ]
    rows["SessionLocks"] = [
        {
            "subject_code": "CS",
            "group_code": "CSE-Y1-A",
            "faculty_employee_id": None,
            "session_number": 1,
            "day": "TUESDAY",
            "start_period": 1,
            "room_code": "T-CR02",
        },
        {
            "subject_code": "MG",
            "group_code": "MBA-Y1-A",
            "faculty_employee_id": None,
            "session_number": 1,
            "day": "MONDAY",
            "start_period": 3,
            "room_code": "M-CR02",
        },
    ]
    # The engineering school lends a lecture hall to the humanities school.
    rows["RoomAllocations"] = [{"room_code": "T-LH01", "school_code": "SOH", "is_active": True}]
    return rows


EXAMPLE_ROWS = _build_examples()
