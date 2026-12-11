"""Django-native isolated solver worker."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

from app.domain.diagnostics import PreSolveError
from app.domain.problem import SchedulingProblem
from app.domain.scheduling_candidate_domains import EmptyDomainsError
from app.domain.timetable_view_builder import view_entries_from_metadata
from app.domain.validator import validate_timetable
from app.export.csv_export import export_timetable_csv, load_previous_placements
from app.export.excel_export import export_all
from app.export.input_snapshot import write_input_snapshot
from app.export.layout import calendar_from_input, entries_from_payload, group_block_rows
from app.optimisation.score_report import (
    assignment_balance_report,
    build_score_report,
    headline_metrics,
    score_report_payload,
    summary_sheet_rows,
    write_score_report,
)
from app.optimisation.solver import InfeasibleTimetableError, SolveCancelledError, solve
from records.models import Room, School
from timetable.models import TimetableRun
from timetable.services import build_timetable_input_from_django, load_render_metadata_from_django


def _update(run_id: str, **values) -> None:
    TimetableRun.objects.filter(id=run_id).update(**values)


def _log(run_id: str, message: str) -> None:
    run = TimetableRun.objects.filter(id=run_id).first()
    if run:
        run.log = (run.log or "") + f"{datetime.now(UTC):%Y-%m-%d %H:%M:%S} {message}\n"
        run.save(update_fields=["log"])


def _payload(result, timetable_input, config, metadata, schools_by_course) -> dict:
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


def execute_run(run_id: str, config, cancel_event: threading.Event, output_dir: str | Path) -> None:
    started = time.perf_counter()
    heartbeat_stop = threading.Event()

    def heartbeat() -> None:
        while not heartbeat_stop.wait(1.0):
            _update(run_id, elapsed_seconds=time.perf_counter() - started)

    heartbeat_thread = threading.Thread(target=heartbeat, daemon=True)
    heartbeat_thread.start()
    try:
        _update(run_id, stage="loading")
        if cancel_event.is_set() or TimetableRun.objects.filter(
            id=run_id, cancel_requested=True
        ).exists():
            raise SolveCancelledError("QUEUED")

        _log(run_id, "Loading scheduling data from the database")
        stability = config.soft.stability_vs_previous
        previous = None
        if stability.enabled:
            output_root = Path(output_dir).resolve()
            previous_path = Path(stability.previous_timetable).resolve()
            if not previous_path.is_relative_to(output_root) or previous_path.suffix != ".csv":
                raise RuntimeError("The previous timetable must be a CSV in the output directory.")
            if previous_path.is_file():
                previous = load_previous_placements(
                    previous_path, dict(Room.objects.values_list("code", "id"))
                )
            else:
                _log(run_id, "Previous timetable CSV not found; skipping stability preference")
        timetable_input = build_timetable_input_from_django(
            config=config, previous_placements=previous,
        )
        metadata = load_render_metadata_from_django()
        schools_by_id = {
            school.id: (school.code, school.name) for school in School.objects.all()
        }
        schools_by_course = {
            metadata[4][course_id][0]: schools_by_id[school_id]
            for course_id, school_id in (timetable_input.course_school_ids or {}).items()
            if course_id in metadata[4] and school_id in schools_by_id
        }
        run_dir = Path(output_dir) / "runs" / run_id
        write_input_snapshot(timetable_input, run_dir / "input_snapshot.json")
        _update(run_id, session_count=len(timetable_input.sessions))
        if not timetable_input.sessions:
            raise RuntimeError("There are no active teaching assignments to schedule.")
        _update(run_id, stage="solving")
        _log(
            run_id,
            f"Loaded {len(timetable_input.sessions)} sessions and "
            f"{len(timetable_input.rooms or ())} rooms; running CP-SAT",
        )
        result = solve(SchedulingProblem(timetable_input), config, cancel_event=cancel_event)
        if cancel_event.is_set():
            raise RuntimeError("Run cancelled by request")
        _update(
            run_id,
            stage="validating",
            solver_status=result.status,
            total_weighted_penalty=sum(p.weighted for p in result.penalties),
        )
        data = _payload(result, timetable_input, config, metadata, schools_by_course)
        if not data["validation"]["is_valid"]:
            raise RuntimeError("The solver result failed independent validation.")
        _update(run_id, stage="exporting")
        run_dir.mkdir(parents=True, exist_ok=True)
        entries = entries_from_payload(data["entries"])
        write_score_report(data["score_report"], run_dir / "score_report.json")
        export_timetable_csv(entries, run_dir / "timetable_master.csv")
        export_all(
            entries,
            run_dir,
            calendar=calendar_from_input(
                timetable_input,
                config.calendar.blocked_slots,
                data["calendar"]["group_blocked_slots"],
            ),
            group_parents=data["group_parents"],
            summary_rows=summary_sheet_rows(data["score_report"]),
        )
        files = [p.name for p in run_dir.iterdir() if p.is_file()]
        if cancel_event.is_set():
            raise RuntimeError("Run cancelled by request")
        completed = TimetableRun.objects.filter(
            id=run_id, status="running", cancel_requested=False
        ).update(
            status="succeeded",
            stage="done",
            result_json=data,
            files_json=files,
            finished_at=datetime.now(UTC),
            elapsed_seconds=time.perf_counter() - started,
        )
        if not completed:
            if TimetableRun.objects.filter(
                id=run_id, status="running", cancel_requested=True
            ).exists():
                raise RuntimeError("Run cancelled by request")
            return
        _log(run_id, "Run completed successfully")
    except (
        PreSolveError,
        EmptyDomainsError,
        InfeasibleTimetableError,
        SolveCancelledError,
        RuntimeError,
    ) as exc:
        _update(
            run_id,
            status="failed",
            stage="failed",
            error_summary=str(exc).splitlines()[0],
            error_detail=str(exc),
            finished_at=datetime.now(UTC),
            elapsed_seconds=time.perf_counter() - started,
        )
        _log(run_id, f"FAILED: {exc}")
    except Exception as exc:
        _update(
            run_id,
            status="failed",
            stage="failed",
            error_summary="Unexpected solver worker error",
            error_detail=f"{type(exc).__name__}: {exc}",
            finished_at=datetime.now(UTC),
            elapsed_seconds=time.perf_counter() - started,
        )
        _log(run_id, f"FAILED: {type(exc).__name__}: {exc}")
    finally:
        heartbeat_stop.set()
        _update(run_id, elapsed_seconds=time.perf_counter() - started)
