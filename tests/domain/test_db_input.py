from sqlalchemy import select

from app.db.models import AcademicGroup, Student, TeachingAssignment
from app.domain.db_input import build_timetable_input_from_db
from app.domain.populations import GroupHierarchy


def test_build_timetable_input_from_seeded_database(seeded_session_factory) -> None:
    with seeded_session_factory() as db:
        timetable_input = build_timetable_input_from_db(db)
        assignments = tuple(
            db.scalars(
                select(TeachingAssignment).where(TeachingAssignment.is_active.is_(True))
            ).all()
        )
        groups = dict(db.execute(select(AcademicGroup.code, AcademicGroup.id)).all())
        students = list(db.scalars(select(Student)))

    assert len(assignments) == 100
    assert len(timetable_input.sessions) == 176
    assert len(timetable_input.rooms or ()) == 100
    assert len(timetable_input.academic_group_capacities or {}) == 29
    assert timetable_input.academic_group_student_ids is not None
    assert len(students) == 505
    assert all(student.name and student.email == f"{student.enrollment_number}@example.edu"
               for student in students)
    assert sum(map(len, timetable_input.academic_group_student_ids.values())) == 505
    hierarchy = GroupHierarchy.from_input(timetable_input)
    for code, count, batch_sizes in (
        ("BTECH-CSE-Y1", 95, [32, 32, 31]),
        ("BTECH-CSE-Y1-B", 94, [32, 31, 31]),
        ("BCA-SE-Y1", 60, [30, 30]),
        ("BCA-SE-Y1-B", 60, [30, 30]),
        ("BSC-DS-Y1", 28, []),
        ("BTECH-CSE-Y2", 57, [29, 28]),
        ("BTECH-CSE-Y3", 24, [24]),
        ("MCA-Y1", 57, [29, 28]),
        ("MTECH-Y1", 30, []),
    ):
        group_id = groups[code]
        assert len(hierarchy.students_of(group_id)) == count
        assert [len(hierarchy.students_of(batch)) for batch in hierarchy.children(group_id)] == (
            batch_sizes
        )
    assert timetable_input.academic_group_capacities[groups["BTECH-CSE-Y3-B1"]] == 30
    assert all(session.duration_periods > 0 for session in timetable_input.sessions)
    assert timetable_input.faculty_designations is not None
    assert set(timetable_input.faculty_designations.values()) <= {
        "PROFESSOR",
        "ASSOCIATE_PROFESSOR",
        "ASSISTANT_PROFESSOR",
        "PHD_SCHOLAR",
    }
