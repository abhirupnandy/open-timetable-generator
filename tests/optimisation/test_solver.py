from dataclasses import replace

from app.core.timetable_config import TimetableConfig
from app.db.models import AssignmentMode, TeachingAssignment
from app.domain.availability import AvailabilityWindow
from app.domain.hard_constraints import HardConflictReason
from app.domain.input_builder import build_timetable_input
from app.domain.placement import SessionPlacement, placements_overlap
from app.domain.problem import SchedulingProblem
from app.domain.resource_availability import ResourceAvailability
from app.domain.room import RoomType, SchedulingRoom
from app.domain.schedule import Timetable
from app.domain.timetable import (
    Day,
    GroupBlockedSlot,
    SchedulingSession,
    SessionLock,
    TimetableInput,
)
from app.domain.validator import validate_timetable
from app.optimisation.solver import solve


def make_room(
    room_id: int = 101,
    capacity: int = 60,
) -> SchedulingRoom:
    return SchedulingRoom(
        id=room_id,
        room_type=RoomType.LECTURE_HALL,
        capacity=capacity,
    )


def make_problem() -> SchedulingProblem:
    sessions = (
        SchedulingSession(
            id="assignment:1:session:1",
            teaching_assignment_id=1,
            subject_id=1,
            course_id=1,
            academic_group_id=1,
            faculty_id=1,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
        SchedulingSession(
            id="assignment:2:session:1",
            teaching_assignment_id=2,
            subject_id=2,
            course_id=1,
            academic_group_id=2,
            faculty_id=2,
            duration_periods=1,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
    )

    return SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY, Day.TUESDAY),
            periods_per_day=4,
            sessions=sessions,
            rooms=(make_room(),),
        ),
    )


def test_solver_places_every_session():
    problem = make_problem()

    result = solve(problem)

    assert len(result.timetable.placements) == 2

    assert {
        placement.session.id
        for placement in result.timetable.placements
    } == {
        "assignment:1:session:1",
        "assignment:2:session:1",
    }


def test_joint_class_with_locked_and_flexible_sessions():
    def assignment(assignment_id, group_id):
        return TeachingAssignment(
            id=assignment_id,
            academic_group_id=group_id,
            subject_id=assignment_id,
            course_id=1,
            faculty_id=assignment_id,
            sessions_per_week=1,
            duration_periods=1,
            mode=AssignmentMode.IN_PERSON,
            required_room_type="LECTURE_HALL",
            is_active=True,
        )

    day = Day.WEDNESDAY
    config = TimetableConfig()
    timetable_input = build_timetable_input(
        [assignment(1, 10), assignment(2, 5), assignment(3, 4)],
        days=(day,),
        periods_per_day=3,
        calendar=config.calendar,
        academic_group_parent_ids={2: None, 3: None, 4: 2, 5: 2, 10: None},
        academic_group_capacities={2: 40, 3: 35, 4: 20, 5: 20},
        academic_group_student_ids={4: (100,), 3: (100,)},
        joint_group_members={10: (2, 3)},
        group_blocked_slots=(GroupBlockedSlot(3, day, 3),),
        session_locks=(SessionLock("assignment:2:session:1", day, 1, room_id=1),),
        rooms=(make_room(1, 40), make_room(2, 74)),
    )
    assert timetable_input.academic_group_capacities[10] == 74

    timetable = solve(SchedulingProblem(timetable_input), config).timetable
    placed = {p.session.teaching_assignment_id: p for p in timetable.placements}
    assert len(timetable.placements) == 3
    assert placed[1].start_period == 2
    assert placed[2].start_period == 1
    assert next(
        booking.room.id
        for booking in timetable.room_assignments
        if booking.placement == placed[1]
    ) == 2
    assert validate_timetable(timetable, timetable_input=timetable_input, config=config).is_valid

    overlapping = replace(
        timetable,
        placements=tuple(
            replace(p, start_period=1) if p == placed[1] else p for p in timetable.placements
        ),
    )
    validation = validate_timetable(overlapping, timetable_input=timetable_input, config=config)
    assert any(
        HardConflictReason.ACADEMIC_GROUP in conflict.reasons for conflict in validation.conflicts
    )


def test_cohort_sharing_a_student_with_a_year_batch_cannot_overlap_the_year_group():
    year, cohort = (
        replace(session, duration_periods=1, mode="ONLINE", required_room_type=None)
        for session in make_problem().sessions
    )
    disjoint = replace(
        cohort, id="third", teaching_assignment_id=3, academic_group_id=3, faculty_id=3
    )
    timetable_input = TimetableInput(
        days=(Day.MONDAY,),
        periods_per_day=2,
        sessions=(year, cohort, disjoint),
        academic_group_parent_ids={1: None, 2: None, 3: None, 4: 1},
        academic_group_student_ids={2: (10, 11), 3: (12,), 4: (10, 13)},
    )
    result = solve(SchedulingProblem(timetable_input))
    placements = {placement.session.id: placement for placement in result.timetable.placements}
    assert not placements_overlap(placements[year.id], placements[cohort.id])
    assert any(
        placements_overlap(placements[disjoint.id], placements[session.id])
        for session in (year, cohort)
    )

    invalid = Timetable(tuple(SessionPlacement(s, Day.MONDAY, 1) for s in (year, cohort, disjoint)))
    conflicts = validate_timetable(invalid, timetable_input=timetable_input).conflicts
    assert [
        (conflict.first_session_id, conflict.second_session_id, conflict.reasons)
        for conflict in conflicts
    ] == [(year.id, cohort.id, (HardConflictReason.ACADEMIC_GROUP,))]


def test_solver_returns_valid_grid_positions():
    problem = make_problem()

    result = solve(problem)

    for placement in result.timetable.placements:
        assert placement.day in (
            Day.MONDAY,
            Day.TUESDAY,
        )
        assert placement.start_period >= 1
        assert placement.end_period <= 4


def test_solver_prevents_faculty_overlap():
    sessions = (
        SchedulingSession(
            id="assignment:1:session:1",
            teaching_assignment_id=1,
            subject_id=1,
            course_id=1,
            academic_group_id=1,
            faculty_id=10,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
        SchedulingSession(
            id="assignment:2:session:1",
            teaching_assignment_id=2,
            subject_id=2,
            course_id=1,
            academic_group_id=2,
            faculty_id=10,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=sessions,
            rooms=(make_room(),),
        ),
    )

    result = solve(problem)

    first, second = result.timetable.placements

    assert first.day != second.day or (
        first.end_period < second.start_period
        or second.end_period < first.start_period
    )


def test_solver_prevents_academic_group_overlap():
    sessions = (
        SchedulingSession(
            id="assignment:1:session:1",
            teaching_assignment_id=1,
            subject_id=1,
            course_id=1,
            academic_group_id=10,
            faculty_id=1,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
        SchedulingSession(
            id="assignment:2:session:1",
            teaching_assignment_id=2,
            subject_id=2,
            course_id=1,
            academic_group_id=10,
            faculty_id=2,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=sessions,
            rooms=(make_room(),),
        ),
    )

    result = solve(problem)

    first, second = result.timetable.placements

    assert first.day != second.day or (
        first.end_period < second.start_period
        or second.end_period < first.start_period
    )


def test_solver_assigns_every_session_exactly_once():
    sessions = (
        SchedulingSession(
            id="assignment:1:session:1",
            teaching_assignment_id=1,
            subject_id=1,
            course_id=1,
            academic_group_id=1,
            faculty_id=1,
            duration_periods=1,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
        SchedulingSession(
            id="assignment:1:session:2",
            teaching_assignment_id=1,
            subject_id=1,
            course_id=1,
            academic_group_id=1,
            faculty_id=1,
            duration_periods=1,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=2,
        ),
        SchedulingSession(
            id="assignment:2:session:1",
            teaching_assignment_id=2,
            subject_id=2,
            course_id=1,
            academic_group_id=2,
            faculty_id=2,
            duration_periods=1,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=sessions,
            rooms=(make_room(),),
        ),
    )

    result = solve(problem)

    placement_ids = [
        placement.session.id
        for placement in result.timetable.placements
    ]

    assert len(placement_ids) == len(sessions)
    assert len(set(placement_ids)) == len(sessions)
    assert set(placement_ids) == {
        "assignment:1:session:1",
        "assignment:1:session:2",
        "assignment:2:session:1",
    }


def test_solver_respects_faculty_availability():
    session = SchedulingSession(
        id="assignment:1:session:1",
        teaching_assignment_id=1,
        subject_id=1,
        course_id=1,
        academic_group_id=1,
        faculty_id=10,
        duration_periods=2,
        mode="IN_PERSON",
        required_room_type="LECTURE_HALL",
        session_number=1,
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=(session,),
            faculty_availability={
                10: ResourceAvailability(
                    resource_id=10,
                    windows=(
                        AvailabilityWindow(
                            day=Day.MONDAY,
                            start_period=2,
                            end_period=3,
                        ),
                    ),
                ),
            },
            rooms=(make_room(),),
        ),
    )

    result = solve(problem)

    assert len(result.timetable.placements) == 1

    placement = result.timetable.placements[0]

    assert placement.session.id == session.id
    assert placement.day == Day.MONDAY
    assert placement.start_period == 2
    assert placement.end_period == 3


def test_solver_prevents_room_overlap():
    sessions = (
        SchedulingSession(
            id="assignment:1:session:1",
            teaching_assignment_id=1,
            subject_id=1,
            course_id=1,
            academic_group_id=1,
            faculty_id=1,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
        SchedulingSession(
            id="assignment:2:session:1",
            teaching_assignment_id=2,
            subject_id=2,
            course_id=1,
            academic_group_id=2,
            faculty_id=2,
            duration_periods=2,
            mode="IN_PERSON",
            required_room_type="LECTURE_HALL",
            session_number=1,
        ),
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=sessions,
            rooms=(make_room(),),
        ),
    )

    result = solve(problem)

    first, second = result.timetable.placements

    assert first.day != second.day or (
        first.end_period < second.start_period
        or second.end_period < first.start_period
    )

    assert len(result.timetable.room_assignments) == 2

    assert {
        assignment.room.id
        for assignment in result.timetable.room_assignments
    } == {101}


def test_solver_supports_online_session_without_room():
    session = SchedulingSession(
        id="assignment:1:session:1",
        teaching_assignment_id=1,
        subject_id=1,
        course_id=1,
        academic_group_id=1,
        faculty_id=1,
        duration_periods=2,
        mode="ONLINE",
        required_room_type=None,
        session_number=1,
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=(session,),
        ),
    )

    result = solve(problem)

    assert len(result.timetable.placements) == 1
    assert result.timetable.placements[0].session.id == session.id
    assert result.timetable.room_assignments == ()


def test_solver_supports_either_session():
    session = SchedulingSession(
        id="assignment:1:session:1",
        teaching_assignment_id=1,
        subject_id=1,
        course_id=1,
        academic_group_id=1,
        faculty_id=1,
        duration_periods=2,
        mode="EITHER",
        required_room_type="LECTURE_HALL",
        session_number=1,
    )

    problem = SchedulingProblem(
        timetable_input=TimetableInput(
            days=(Day.MONDAY,),
            periods_per_day=4,
            sessions=(session,),
            rooms=(make_room(),),
        ),
    )

    result = solve(problem)

    assert len(result.timetable.placements) == 1
    assert result.timetable.placements[0].session.id == session.id

    assert len(result.timetable.room_assignments) in (0, 1)

    if result.timetable.room_assignments:
        assert result.timetable.room_assignments[0].room.id == 101
