"""Run a single PostgreSQL-backed solver job without an application server."""

from __future__ import annotations

import argparse
import json
import signal
import threading
from pathlib import Path


def _event(stage: str, message: str, **fields: object) -> None:
    print(json.dumps({"stage": stage, "message": message, **fields}), flush=True)


def _write_result(directory: Path, result: dict) -> None:
    temporary = directory / "solver-result.tmp"
    temporary.write_text(json.dumps({"version": 1, **result}), encoding="utf-8")
    temporary.replace(directory / "solver-result.json")


def main() -> int:
    cancelled = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: cancelled.set())
    signal.signal(signal.SIGINT, lambda *_: cancelled.set())

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--history-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    try:
        _solve(args.config, args.output_dir, args.history_dir, cancelled)
    except Exception as exc:
        message = "Run cancelled by request" if cancelled.is_set() else str(exc)
        _write_result(
            args.output_dir,
            {"status": "cancelled" if cancelled.is_set() else "failed", "detail": message},
        )
        _event("failed", message)
        return 130 if cancelled.is_set() else 1
    return 0


def _solve(
    config_path: Path, directory: Path, history_dir: Path, cancelled: threading.Event
) -> None:
    from sqlalchemy import select
    from sqlalchemy.orm import Session

    from app.core.timetable_config import TimetableConfig
    from app.db.models import School
    from app.db.session import engine
    from app.domain.db_input import build_timetable_input_from_db
    from app.domain.db_render_data import load_render_metadata
    from app.domain.problem import SchedulingProblem
    from app.export.csv_export import export_timetable_csv, load_previous_placements
    from app.export.input_snapshot import write_input_snapshot
    from app.export.layout import entries_from_payload
    from app.optimisation.score_report import write_score_report
    from app.optimisation.solver import solve
    from app.solve_result import build_result_payload

    config = TimetableConfig.model_validate_json(config_path.read_bytes())
    _event("loading", "Loading scheduling data from PostgreSQL")
    with (
        engine.connect().execution_options(
            isolation_level="REPEATABLE READ", postgresql_readonly=True
        ) as connection,
        Session(connection) as session,
    ):
        metadata = load_render_metadata(session)
        previous = None
        stability = config.soft.stability_vs_previous
        if stability.enabled:
            previous_path = Path(stability.previous_timetable).resolve()
            if (
                not previous_path.is_relative_to(history_dir.resolve())
                or previous_path.suffix != ".csv"
            ):
                raise ValueError("The previous timetable must be a CSV in the output directory.")
            if previous_path.is_file():
                previous = load_previous_placements(
                    previous_path, {code: identifier for identifier, code in metadata[3].items()}
                )
            else:
                _event("loading", "Previous timetable CSV not found")
        timetable_input = build_timetable_input_from_db(
            session, config, previous_placements=previous
        )
        schools = {
            school.id: (school.code, school.name)
            for school in session.scalars(select(School))
        }
    schools_by_course = {
        metadata[4][course_id][0]: schools[school_id]
        for course_id, school_id in (timetable_input.course_school_ids or {}).items()
        if course_id in metadata[4] and school_id in schools
    }
    if cancelled.is_set():
        raise RuntimeError("Run cancelled by request")
    write_input_snapshot(timetable_input, directory / "input_snapshot.json")
    if not timetable_input.sessions:
        raise ValueError("There are no active teaching assignments to schedule.")
    _event(
        "solving",
        f"Loaded {len(timetable_input.sessions)} sessions; running CP-SAT",
        session_count=len(timetable_input.sessions),
    )
    result = solve(SchedulingProblem(timetable_input), config, cancel_event=cancelled)
    if cancelled.is_set():
        raise RuntimeError("Run cancelled by request")
    _event("validating", "Checking the solver result")
    payload = build_result_payload(result, timetable_input, config, metadata, schools_by_course)
    if not payload["validation"]["is_valid"]:
        raise RuntimeError("The solver result failed independent validation.")
    write_score_report(payload["score_report"], directory / "score_report.json")
    entries = entries_from_payload(payload["entries"])
    export_timetable_csv(entries, directory / "timetable_master.csv")
    _write_result(
        directory,
        {
            "status": "succeeded",
            "solver_status": result.status,
            "session_count": len(timetable_input.sessions),
            "total_weighted_penalty": sum(item.weighted for item in result.penalties),
            "result": payload,
        },
    )


if __name__ == "__main__":
    raise SystemExit(main())
