from app.domain.conflicts import (
    academic_group_conflict,
    conflicts_in_entries,
    faculty_conflict,
)
from app.domain.placement import SessionPlacement
from app.domain.timetable import Day, SchedulingSession


def make_session(
    *,
    session_id: str,
    faculty_id: int = 40,
    academic_group_id: int = 30,
    duration_periods: int = 2,
) -> SchedulingSession:
    return SchedulingSession(
        id=session_id,
        teaching_assignment_id=1,
        subject_id=10,
        course_id=20,
        academic_group_id=academic_group_id,
        faculty_id=faculty_id,
        duration_periods=duration_periods,
        mode="IN_PERSON",
        required_room_type="LECTURE_HALL",
        session_number=1,
    )


def make_placement(
    *,
    session: SchedulingSession,
    day: Day = Day.MONDAY,
    start_period: int = 2,
) -> SessionPlacement:
    return SessionPlacement(
        session=session,
        day=day,
        start_period=start_period,
    )


def test_faculty_conflict_when_same_faculty_overlaps():
    first = make_placement(
        session=make_session(session_id="session-1", faculty_id=10),
    )

    second = make_placement(
        session=make_session(session_id="session-2", faculty_id=10),
        start_period=3,
    )

    assert faculty_conflict(first, second)


def test_no_faculty_conflict_when_faculty_differs():
    first = make_placement(
        session=make_session(session_id="session-1", faculty_id=10),
    )

    second = make_placement(
        session=make_session(session_id="session-2", faculty_id=20),
        start_period=3,
    )

    assert not faculty_conflict(first, second)


def test_no_faculty_conflict_when_times_do_not_overlap():
    first = make_placement(
        session=make_session(session_id="session-1", faculty_id=10),
    )

    second = make_placement(
        session=make_session(session_id="session-2", faculty_id=10),
        start_period=4,
    )

    assert not faculty_conflict(first, second)


def test_no_faculty_conflict_on_different_days():
    first = make_placement(
        session=make_session(session_id="session-1", faculty_id=10),
    )

    second = make_placement(
        session=make_session(
            session_id="session-2",
            faculty_id=10,
        ),
        day=Day.TUESDAY,
    )

    assert not faculty_conflict(first, second)


def test_academic_group_conflict_when_same_group_overlaps():
    first = make_placement(
        session=make_session(session_id="session-1", academic_group_id=30),
    )

    second = make_placement(
        session=make_session(
            session_id="session-2",
            academic_group_id=30,
        ),
        start_period=3,
    )

    assert academic_group_conflict(first, second)


def test_no_academic_group_conflict_when_group_differs():
    first = make_placement(
        session=make_session(session_id="session-1", academic_group_id=30),
    )

    second = make_placement(
        session=make_session(
            session_id="session-2",
            academic_group_id=40,
        ),
        start_period=3,
    )

    assert not academic_group_conflict(first, second)


def test_no_academic_group_conflict_when_times_do_not_overlap():
    first = make_placement(
        session=make_session(session_id="session-1", academic_group_id=30),
    )

    second = make_placement(
        session=make_session(
            session_id="session-2",
            academic_group_id=30,
        ),
        start_period=4,
    )

    assert not academic_group_conflict(first, second)


def make_entry(**overrides) -> dict:
    entry = {
        "session_id": "session-1",
        "day": "MONDAY",
        "start_period": 2,
        "end_period": 2,
        "group_code": "G1",
        "faculty_code": "F1",
        "room": "R1",
    }
    entry.update(overrides)
    return entry


def test_conflicts_in_entries_flags_overlapping_faculty_group_and_room():
    first = make_entry(session_id="session-1")
    second = make_entry(session_id="session-2")

    violations = conflicts_in_entries([first, second])

    reasons = {item["reason"] for item in violations}
    assert reasons == {"FACULTY", "ACADEMIC_GROUP", "ROOM"}


def test_conflicts_in_entries_tolerates_missing_faculty_code():
    # Runs made before faculty designations were recorded omit faculty_code
    # entirely rather than setting it to None; the check must fall back to
    # the faculty display name instead of raising KeyError.
    first = make_entry(session_id="session-1", faculty="Dr A")
    second = make_entry(session_id="session-2", faculty="Dr A")
    del first["faculty_code"]
    del second["faculty_code"]

    violations = conflicts_in_entries([first, second])

    assert {item["reason"] for item in violations} >= {"FACULTY"}


def test_conflicts_in_entries_ignores_non_overlapping_or_distinct_entries():
    same_day_no_overlap = [
        make_entry(session_id="session-1", start_period=1, end_period=1),
        make_entry(session_id="session-2", start_period=2, end_period=2),
    ]
    assert conflicts_in_entries(same_day_no_overlap) == []

    different_resources = [
        make_entry(session_id="session-1", faculty_code="F1", group_code="G1", room="R1"),
        make_entry(session_id="session-2", faculty_code="F2", group_code="G2", room="R2"),
    ]
    assert conflicts_in_entries(different_resources) == []

    online_sessions = [
        make_entry(session_id="session-1", faculty_code="F1", group_code="G1", room=None),
        make_entry(session_id="session-2", faculty_code="F2", group_code="G2", room=None),
    ]
    assert conflicts_in_entries(online_sessions) == []