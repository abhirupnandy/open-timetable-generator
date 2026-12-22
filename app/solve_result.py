"""Build the result consumed by the timetable application."""

from __future__ import annotations

from dataclasses import replace

from app.domain.timetable_view_builder import view_entries_from_metadata
from app.domain.validator import validate_timetable
from app.export.layout import group_block_rows
from app.optimisation.score_report import (
    assignment_balance_report,
    build_score_report,
    headline_metrics,
    score_report_payload,
)


def build_result_payload(result, timetable_input, config, metadata, schools_by_course) -> dict:
    validation = validate_timetable(
        result.timetable,
        timetable_input.academic_group_parent_ids,
        timetable_input=timetable_input,
        config=config,
    )
    score = build_score_report(result, timetable_input, config)
    report = score_report_payload(
        score,
        result,
        headline_metrics(result.timetable, timetable_input, config),
        assignment_balance_report(result, timetable_input, config),
    )
    entries = tuple(
        replace(entry, school=schools_by_course.get(entry.course_code, ("", ""))[1])
        for entry in view_entries_from_metadata(
            metadata, result.timetable, joint_group_members=timetable_input.joint_group_members,
        )
    )
    codes = {i: v[0] for i, v in metadata[1].items()}
    times = timetable_input.period_times or {}
    data = {
        "score_report": report,
        "validation": {
            "is_valid": validation.is_valid,
            "conflicts": len(validation.conflicts),
            "violations": [
                {"reason": v.reason.value, "message": v.message}
                for v in validation.violations[:100]
            ],
        },
        "diagnostics": [str(item) for item in result.diagnostics],
        "calendar": {
            "days": [day.value for day in timetable_input.days],
            "periods": [
                {
                    "number": n,
                    "start": f"{times[n][0] // 60:02d}:{times[n][0] % 60:02d}"
                    if n in times
                    else None,
                    "end": f"{times[n][1] // 60:02d}:{times[n][1] % 60:02d}"
                    if n in times
                    else None,
                }
                for n in range(1, timetable_input.periods_per_day + 1)
            ],
            "lunch_after_period": timetable_input.lunch_after_period,
            "staggered_lunch_period": timetable_input.staggered_lunch_period,
            "blocked_slots": [
                {"day": str(s.day), "period": s.period, "label": s.label}
                for s in config.calendar.blocked_slots
            ],
            "group_blocked_slots": group_block_rows(
                timetable_input,
                {i: v[0] for i, v in metadata[1].items()},
                config.hard.group_blocked_slots.enabled,
            ),
        },
        "group_parents": {
            codes[i]: codes.get(parent) if parent is not None else None
            for i, parent in (timetable_input.academic_group_parent_ids or {}).items()
            if i in codes
        },
        "entries": [
            {
                "session_id": e.session_id,
                "day": e.day.value,
                "start_period": e.start_period,
                "end_period": e.end_period,
                "subject": e.subject_name,
                "course_code": e.course_code,
                "course_name": e.course_name,
                "group_code": e.academic_group_code,
                "group_name": e.academic_group_name,
                "attending_group_codes": list(e.attending_group_codes),
                "faculty": e.faculty_name,
                "faculty_code": e.faculty_code,
                "faculty_designation": e.faculty_designation,
                "room": e.room_name,
                "school": e.school,
                "school_code": schools_by_course.get(e.course_code, ("", ""))[0],
            }
            for e in entries
        ],
    }
    return data
