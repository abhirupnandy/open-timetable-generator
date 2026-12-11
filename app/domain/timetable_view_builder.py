from __future__ import annotations

from sqlalchemy.orm import Session

from app.domain.db_render_data import load_render_metadata
from app.domain.schedule import Timetable
from app.domain.timetable_views import TimetableViewEntry


def build_timetable_view_entries(
    db: Session,
    timetable: Timetable,
    *,
    joint_group_members: dict[int, tuple[int, ...]] | None = None,
) -> tuple[TimetableViewEntry, ...]:
    """Build human-readable entries from the canonical timetable."""

    return view_entries_from_metadata(
        load_render_metadata(db), timetable, joint_group_members=joint_group_members,
    )


def view_entries_from_metadata(
    metadata: tuple,
    timetable: Timetable,
    *,
    joint_group_members: dict[int, tuple[int, ...]] | None = None,
) -> tuple[TimetableViewEntry, ...]:
    """Build view entries from preloaded ``load_render_metadata`` output."""

    (
        subject_names,
        group_metadata,
        faculty_names,
        room_names,
        course_metadata,
        *rest,
    ) = metadata
    faculty_details = rest[0] if rest else {}
    joint_members = joint_group_members or {}

    room_by_session_id = {
        assignment.placement.session.id: assignment.room.id
        for assignment in timetable.room_assignments
    }

    entries: list[TimetableViewEntry] = []

    for placement in timetable.placements:
        session = placement.session

        group_code, group_name = group_metadata[session.academic_group_id]
        course_code, course_name = course_metadata[session.course_id]

        room_id = room_by_session_id.get(session.id)

        entries.append(
            TimetableViewEntry(
                session_id=session.id,
                day=placement.day,
                start_period=placement.start_period,
                end_period=placement.end_period,
                subject_name=subject_names[session.subject_id],
                course_code=course_code,
                course_name=course_name,
                academic_group_name=group_name,
                academic_group_code=group_code,
                faculty_name=faculty_names[session.faculty_id],
                room_name=room_names[room_id] if room_id is not None else None,
                faculty_code=faculty_details.get(session.faculty_id, ("", ""))[0],
                faculty_designation=faculty_details.get(session.faculty_id, ("", ""))[1],
                attending_group_codes=tuple(
                    group_metadata[member_id][0]
                    for member_id in joint_members.get(session.academic_group_id, ())
                ),
            )
        )

    return tuple(entries)
