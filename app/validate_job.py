"""Validate a timetable draft using the same hard rules as the solver."""

from __future__ import annotations

import json
import sys
from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.timetable_config import TimetableConfig
from app.db.models import Faculty, Room
from app.db.session import engine
from app.domain.db_input import build_timetable_input_from_db
from app.domain.db_render_data import load_render_metadata
from app.domain.placement import SessionPlacement
from app.domain.room_assignment import RoomAssignment
from app.domain.schedule import Timetable
from app.domain.timetable import Day
from app.domain.validator import validate_timetable


def check(result: dict, config: TimetableConfig) -> dict:
    with (
        engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as connection,
        Session(connection) as db,
    ):
        rooms = {room.code: room for room in db.scalars(select(Room).where(Room.is_active))}
        faculty = {
            member.employee_id: member for member in db.scalars(
                select(Faculty).where(Faculty.is_active)
            )
        }
        original_input = build_timetable_input_from_db(db, config)
        subjects, groups, _, _, courses, _ = load_render_metadata(db)
        for room in rooms.values():
            db.expunge(room)
        for member in faculty.values():
            db.expunge(member)
    rooms_by_name = {}
    for room in rooms.values():
        rooms_by_name[room.name] = room if room.name not in rooms_by_name else None
    sessions = {item.id: item for item in original_input.sessions}
    domain_rooms = {room.id: room for room in original_input.rooms or ()}
    calendar = result.get("calendar") or {}
    entries = result.get("entries") or []
    placements = []
    assignments = []
    for entry in entries:
        session = sessions.get(entry["session_id"])
        member = faculty.get(entry.get("faculty_code"))
        if (
            session is None
            or member is None
            or groups.get(session.academic_group_id, (None,))[0] != entry["group_code"]
            or courses.get(session.course_id, (None,))[0] != entry["course_code"]
            or subjects.get(session.subject_id) != entry["subject"]
        ):
            raise ValueError("Scheduling data changed. Generate a new run before editing.")
        try:
            day = Day(entry["day"])
        except ValueError as exc:
            raise ValueError("Invalid timetable day") from exc
        if calendar.get("days") and day.value not in calendar["days"]:
            raise ValueError("The selected day is outside the run calendar")
        if entry["start_period"] < 1 or (
            calendar.get("periods") and entry["end_period"] > len(calendar["periods"])
        ):
            raise ValueError("The selected period is outside the run calendar")
        if entry["end_period"] - entry["start_period"] + 1 != session.duration_periods:
            raise ValueError(
                "Session duration changed. Generate a new run before editing."
            )
        placement = SessionPlacement(
            replace(session, faculty_id=member.id), day, entry["start_period"]
        )
        placements.append(placement)
        if room_value := entry.get("room"):
            room = rooms.get(room_value) or rooms_by_name.get(room_value)
            if room is None or room.id not in domain_rooms:
                raise ValueError("A room changed. Generate a new run before editing.")
            entry["room"] = room.code
            assignments.append(RoomAssignment(placement, domain_rooms[room.id]))

    validation = validate_timetable(
        Timetable(tuple(placements), tuple(assignments)),
        timetable_input=replace(
            original_input, sessions=tuple(sessions[entry["session_id"]] for entry in entries)
        ),
        config=config,
    )
    violations = [
        {"reason": item.reason.value, "message": item.message} for item in validation.violations
    ]
    violations.extend(
        {
            "reason": ", ".join(reason.value for reason in conflict.reasons),
            "message": (
                f"{conflict.first_session_id} conflicts with {conflict.second_session_id}"
            ),
        }
        for conflict in validation.conflicts
    )
    result.pop("score_report", None)
    result.pop("diagnostics", None)
    result["validation"] = {
        "is_valid": validation.is_valid,
        "conflicts": len(validation.conflicts),
        "violations": violations,
    }
    return result



def main() -> None:
    data = json.load(sys.stdin)
    try:
        result = check(data["result"], TimetableConfig.model_validate(data["config"]))
    except ValueError as error:
        print(json.dumps({"error": str(error)}))
    else:
        print(json.dumps({"result": result}))


if __name__ == "__main__":
    main()
