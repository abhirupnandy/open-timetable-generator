"""Timetable generation endpoints.

A run is recorded in the ``timetable_runs`` table as soon as it is
requested, then executed in a standalone OS process (``app.solver_worker``;
CP-SAT can take minutes) so it can be cancelled and so it works correctly
under multiple uvicorn workers. Each stage appends to the run's log.
Failures are stored with a short summary (why it failed) and full detail
(diagnostics or traceback), so past failures stay visible after a restart.
Exports go to ``<output_dir>/runs/<id>/``.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import sys
import threading
import time
import traceback
import uuid
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.api.v1._common import get_config_store, get_timetable_config
from app.api.v1.auth import get_current_user, is_staff, require_staff
from app.core.config import settings
from app.core.timetable_config import MAX_SOLVER_TIME_SECONDS, ConfigStore, TimetableConfig
from app.db.models import Faculty, Room, TimetableRun, User
from app.db.session import get_session_factory
from app.domain.conflicts import conflicts_in_entries
from app.domain.db_input import build_timetable_input_from_db
from app.domain.db_render_data import load_render_metadata
from app.domain.diagnostics import PreSolveError
from app.domain.problem import SchedulingProblem
from app.domain.scheduling_candidate_domains import EmptyDomainsError
from app.domain.timetable import TimetableInput
from app.domain.timetable_view_builder import view_entries_from_metadata
from app.domain.validator import validate_timetable
from app.export.csv_export import export_timetable_csv
from app.export.excel_export import export_all
from app.export.input_snapshot import write_input_snapshot
from app.export.layout import (
    calendar_from_input,
    calendar_from_payload,
    entries_from_payload,
    group_block_rows,
)
from app.export.pdf_export import timetable_pdf
from app.optimisation.score_report import (
    assignment_balance_report,
    build_score_report,
    headline_metrics,
    score_report_payload,
    summary_sheet_rows,
    write_score_report,
)
from app.optimisation.solver import (
    InfeasibleTimetableError,
    SolveCancelledError,
    SolverResult,
    solve,
)

logger = logging.getLogger("timetable.runs")

router = APIRouter(prefix="/timetable", tags=["Timetable"])

# Repo root, so the solver worker subprocess can be launched with `-m` from a
# known ``cwd`` regardless of the API process's own working directory.
_REPO_ROOT = Path(__file__).resolve().parents[3]


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True

EXPORT_FILES = {
    "timetable_master.csv": "Master CSV",
    "timetable_master.xlsx": "Master workbook (with Summary)",
    "timetable_by_day.xlsx": "By day",
    "timetable_by_faculty.xlsx": "By faculty",
    "grid_by_group.xlsx": "Grid by group",
    "grid_by_faculty.xlsx": "Grid by faculty",
    "grid_by_room.xlsx": "Grid by room",
    "score_report.json": "Score report (JSON)",
    "config_snapshot.json": "Configuration snapshot (JSON)",
    "input_snapshot.json": "Input data snapshot (JSON)",
}


class RunRequest(BaseModel):
    max_time_seconds: float | None = Field(
        default=None, gt=0, le=MAX_SOLVER_TIME_SECONDS
    )


class SessionEditRequest(BaseModel):
    session_id: str
    day: str
    start_period: int = Field(gt=0)
    room: str | None = None
    faculty_code: str | None = None


class EditRunRequest(BaseModel):
    edits: list[SessionEditRequest] = Field(min_length=1)


class RunFailure(Exception):
    """A run failed for a reason the user can act on."""

    def __init__(self, summary: str, detail: str = "") -> None:
        super().__init__(summary)
        self.summary = summary
        self.detail = detail


# ---------------------------------------------------------------------------
# Serialisation
# ---------------------------------------------------------------------------


def _elapsed(run: TimetableRun) -> float:
    if run.status == "running":
        started = run.started_at if run.started_at.tzinfo else run.started_at.replace(tzinfo=UTC)
        return (datetime.now(UTC) - started).total_seconds()
    return run.elapsed_seconds


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return (value if value.tzinfo else value.replace(tzinfo=UTC)).isoformat()


def run_summary(run: TimetableRun) -> dict:
    return {
        "id": run.id,
        "status": run.status,
        "stage": run.stage,
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "elapsed_seconds": round(_elapsed(run), 2),
        "max_time_seconds": run.max_time_seconds,
        "session_count": run.session_count,
        "solver_status": run.solver_status,
        "total_weighted_penalty": run.total_weighted_penalty,
        "error": run.error_summary,
        "cancel_requested": run.cancel_requested,
        "published": run.published,
        "source_run_id": run.source_run_id,
        "is_edited": run.is_edited,
    }


def run_detail(run: TimetableRun) -> dict:
    files = json.loads(run.files_json or "[]")
    return {
        **run_summary(run),
        "error_detail": run.error_detail,
        "log": run.log,
        "files": [{"name": name, "label": EXPORT_FILES.get(name, name)} for name in files],
        "result": json.loads(run.result_json) if run.result_json else None,
    }


# ---------------------------------------------------------------------------
# Run manager
# ---------------------------------------------------------------------------


class RunManager:
    """Starts runs in a separate OS process and records them in the database.

    The solve itself happens in ``app.solver_worker``, a standalone process
    spawned per run. That keeps a run cancellable (it has its own PID to
    signal) and correct under multiple uvicorn workers (state lives in the
    database and the OS process table, not in one worker's thread objects).
    """

    def __init__(
        self, session_factory: sessionmaker, output_dir: Path, *, recover: bool = True
    ) -> None:
        self.session_factory = session_factory
        self.output_dir = Path(output_dir)
        self._lock = threading.Lock()
        self._processes: dict[str, subprocess.Popen] = {}
        if recover:
            self._recover_interrupted_runs()

    def _database_url(self) -> str:
        return str(self.session_factory.kw["bind"].url)

    def _recover_interrupted_runs(self) -> None:
        try:
            with self.session_factory() as db:
                stale = db.scalars(
                    select(TimetableRun).where(TimetableRun.status == "running")
                ).all()
                for run in stale:
                    if run.pid and _pid_alive(run.pid):
                        # Still solving in its own process; it will update
                        # itself when it finishes.
                        continue
                    run.status = "failed"
                    run.error_summary = "The server stopped while this run was in progress."
                    run.error_detail = (
                        "The run was interrupted (server restart or crash) "
                        f"during stage '{run.stage}'. Start a new run."
                    )
                    run.finished_at = datetime.now(UTC)
                    run.log = (run.log or "") + f"{_stamp()} Interrupted by server restart\n"
                db.commit()
        except Exception:  # noqa: BLE001 - table may not exist before migrations
            logger.warning("Could not check for interrupted runs", exc_info=True)

    def files_dir(self, run_id: str) -> Path:
        return self.output_dir / "runs" / run_id

    def start(self, config: TimetableConfig) -> TimetableRun:
        with self._lock:
            with self.session_factory() as db:
                active = db.scalar(
                    select(TimetableRun.id).where(TimetableRun.status == "running").limit(1)
                )
                if active is not None:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=f"Run {active} is still in progress; wait for it to finish",
                    )
                run = TimetableRun(
                    id=uuid.uuid4().hex[:12],
                    status="running",
                    stage="queued",
                    started_at=datetime.now(UTC),
                    max_time_seconds=config.solver.max_time_seconds,
                    elapsed_seconds=0.0,
                    session_count=0,
                    log=(
                        f"{_stamp()} Run requested "
                        f"(time limit {config.solver.max_time_seconds:g}s)\n"
                    ),
                    files_json="[]",
                )
                db.add(run)
                db.commit()
                db.refresh(run)
                db.expunge(run)

            config_dir = self.files_dir(run.id)
            config_dir.mkdir(parents=True, exist_ok=True)
            config_path = config_dir / "config_snapshot.json"
            config_path.write_text(config.model_dump_json())

            env = {
                **os.environ,
                "DATABASE_URL": self._database_url(),
                "OUTPUT_DIR": str(self.output_dir),
            }
            process = subprocess.Popen(
                [sys.executable, "-m", "app.solver_worker", run.id, str(config_path)],
                cwd=str(_REPO_ROOT),
                env=env,
            )
            self._processes[run.id] = process
            self._update(run.id, pid=process.pid)
            run.pid = process.pid
            return run

    def wait(self, run_id: str, timeout: float = 120.0) -> None:
        """Block until a run's process finishes (used by tests)."""

        process = self._processes.get(run_id)
        if process is not None:
            try:
                process.wait(timeout)
            except subprocess.TimeoutExpired:
                pass
            return

        # No local handle to the process (e.g. a different API worker
        # started it): poll the database instead.
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self.session_factory() as db:
                run = db.get(TimetableRun, run_id)
                if run is None or run.status != "running":
                    return
            time.sleep(0.2)

    def cancel(self, run_id: str) -> TimetableRun:
        with self.session_factory() as db:
            run = db.get(TimetableRun, run_id)
            if run is None:
                raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
            if run.status != "running":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT, detail=f"Run {run_id} is not running"
                )
            run.cancel_requested = True
            run.log = (run.log or "") + f"{_stamp()} Cancellation requested\n"
            db.commit()
            db.refresh(run)
            db.expunge(run)
            pid = run.pid

        if pid:
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return run

    def publish(self, run_id: str) -> TimetableRun:
        """Make this run the one faculty see; unpublishes any other run."""

        with self.session_factory() as db:
            run = db.get(TimetableRun, run_id)
            if run is None:
                raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
            if run.status != "succeeded":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only a succeeded run can be published",
                )
            for other in db.scalars(
                select(TimetableRun).where(TimetableRun.published.is_(True))
            ).all():
                other.published = False
            run.published = True
            db.commit()
            db.refresh(run)
            db.expunge(run)
        return run

    def unpublish(self, run_id: str) -> TimetableRun:
        with self.session_factory() as db:
            run = db.get(TimetableRun, run_id)
            if run is None:
                raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
            run.published = False
            db.commit()
            db.refresh(run)
            db.expunge(run)
        return run

    def create_edited_run(self, source_id: str, edits: list[SessionEditRequest]) -> TimetableRun:
        """Apply manual edits to a succeeded run's result, as a new derived run.

        Never mutates the source run. The new run's status reflects whether
        the edited entries still pass a best-effort conflict check
        (``"succeeded"`` if clean, ``"failed"`` otherwise) so the existing
        ``publish()`` guard (status must be ``"succeeded"``) naturally blocks
        publishing an edit that introduces a conflict, without new gating
        logic. Saving the edit itself is never rejected for conflicts.
        """

        with self.session_factory() as db:
            source = db.get(TimetableRun, source_id)
            if source is None:
                raise HTTPException(status_code=404, detail=f"Run {source_id} not found")
            if source.status != "succeeded" or not source.result_json:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Only a succeeded run with a result can be edited",
                )
            result = json.loads(source.result_json)
            entries_by_id = {entry["session_id"]: entry for entry in result.get("entries", [])}

            rooms_by_code = {room.code: room for room in db.scalars(select(Room)).all()}
            faculty_by_code = {
                member.employee_id: member for member in db.scalars(select(Faculty)).all()
            }

            for edit in edits:
                entry = entries_by_id.get(edit.session_id)
                if entry is None:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Session {edit.session_id} is not in run {source_id}",
                    )
                if edit.room is not None and edit.room not in rooms_by_code:
                    raise HTTPException(
                        status_code=422, detail=f"Unknown room code {edit.room!r}"
                    )
                if edit.faculty_code is not None and edit.faculty_code not in faculty_by_code:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Unknown faculty code {edit.faculty_code!r}",
                    )

                duration = entry["end_period"] - entry["start_period"]
                entry["day"] = edit.day
                entry["start_period"] = edit.start_period
                entry["end_period"] = edit.start_period + duration
                entry["room"] = rooms_by_code[edit.room].name if edit.room is not None else None
                if edit.faculty_code is not None:
                    member = faculty_by_code[edit.faculty_code]
                    entry["faculty"] = member.name
                    entry["faculty_code"] = member.employee_id
                    entry["faculty_designation"] = member.designation.value

            violations = conflicts_in_entries(list(entries_by_id.values()))
            result["validation"] = {
                "is_valid": not violations,
                "conflicts": len(violations),
                "violations": violations,
            }

            new_id = uuid.uuid4().hex[:12]
            now = datetime.now(UTC)
            new_run = TimetableRun(
                id=new_id,
                status="succeeded" if not violations else "failed",
                stage="done",
                started_at=now,
                finished_at=now,
                elapsed_seconds=0.0,
                max_time_seconds=source.max_time_seconds,
                session_count=source.session_count,
                solver_status=source.solver_status,
                total_weighted_penalty=source.total_weighted_penalty,
                error_summary=(
                    None
                    if not violations
                    else f"{len(violations)} scheduling conflict(s) introduced by manual edit."
                ),
                log=f"{_stamp()} Derived from run {source_id} via manual edit\n",
                result_json=json.dumps(result),
                files_json="[]",
                published=False,
                source_run_id=source_id,
                is_edited=True,
            )
            db.add(new_run)
            db.commit()
            db.refresh(new_run)
            db.expunge(new_run)

        source_files_dir = self.files_dir(source_id)
        new_files_dir = self.files_dir(new_id)
        new_files_dir.mkdir(parents=True, exist_ok=True)
        carried_files: list[str] = []
        for name in ("config_snapshot.json", "input_snapshot.json"):
            source_path = source_files_dir / name
            if source_path.exists():
                (new_files_dir / name).write_bytes(source_path.read_bytes())
                carried_files.append(name)
        if carried_files:
            self._update(new_id, files_json=json.dumps(carried_files))
            new_run.files_json = json.dumps(carried_files)

        return new_run

    # -- worker -----------------------------------------------------------
    # Executed inside the solver worker subprocess (see app.solver_worker),
    # not the API process.

    def _update(self, run_id: str, **values) -> None:
        log_line = values.pop("log_line", None)
        if os.getenv("DJANGO_WORKER") == "1":
            os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
            import django

            django.setup()
            from timetable.models import TimetableRun as DjangoTimetableRun

            if log_line:
                django_run = DjangoTimetableRun.objects.filter(id=run_id).first()
                if django_run is None:
                    return
                values["log"] = (django_run.log or "") + f"{_stamp()} {log_line}\n"
            DjangoTimetableRun.objects.filter(id=run_id).update(**values)
            return
        with self.session_factory() as db:
            run = db.get(TimetableRun, run_id)
            if run is None:
                return
            for key, value in values.items():
                setattr(run, key, value)
            if log_line:
                run.log = (run.log or "") + f"{_stamp()} {log_line}\n"
            db.commit()

    def _stage(self, run_id: str, stage: str, message: str) -> None:
        logger.info("[run %s] %s", run_id, message)
        self._update(run_id, stage=stage, log_line=message)

    def _execute(
        self,
        run_id: str,
        config: TimetableConfig,
        cancel_event: threading.Event | None = None,
    ) -> None:
        start = time.perf_counter()
        try:
            result_data, files, solver_result = self._run(run_id, config, cancel_event)
            report = result_data["score_report"]
            validation = result_data["validation"]
            values = {
                "status": "succeeded" if validation["is_valid"] else "failed",
                "stage": "done",
                "solver_status": solver_result.status,
                "total_weighted_penalty": report["total_weighted_penalty"],
                "result_json": json.dumps(result_data),
                "files_json": json.dumps(files),
            }
            if not validation["is_valid"]:
                values["error_summary"] = (
                    "The solver's timetable failed independent validation "
                    f"({validation['conflicts']} conflicts, {len(validation['violations'])} "
                    "violations). This indicates a modelling bug; please report it."
                )
                values["error_detail"] = "\n".join(
                    f"{item['reason']}: {item['message']}" for item in validation["violations"]
                )
            self._update(
                run_id,
                log_line=(
                    f"Finished: {values['status']} (penalty {report['total_weighted_penalty']})"
                ),
                **values,
            )
        except RunFailure as failure:
            logger.warning("[run %s] failed: %s\n%s", run_id, failure.summary, failure.detail)
            self._update(
                run_id,
                status="failed",
                error_summary=failure.summary,
                error_detail=failure.detail,
                log_line=f"FAILED: {failure.summary}",
                files_json=json.dumps(_available_export_files(self.files_dir(run_id))),
            )
        except Exception as exc:  # noqa: BLE001 - every failure is recorded
            logger.exception("[run %s] crashed", run_id)
            self._update(
                run_id,
                status="failed",
                error_summary=f"Unexpected error: {type(exc).__name__}: {exc}",
                error_detail=traceback.format_exc(),
                log_line=f"FAILED with unexpected error: {type(exc).__name__}: {exc}",
                files_json=json.dumps(_available_export_files(self.files_dir(run_id))),
            )
        finally:
            self._update(
                run_id,
                finished_at=datetime.now(UTC),
                elapsed_seconds=time.perf_counter() - start,
            )
            self._processes.pop(run_id, None)

    def _run(
        self,
        run_id: str,
        config: TimetableConfig,
        cancel_event: threading.Event | None = None,
    ) -> tuple[dict, list[str], SolverResult]:
        if cancel_event is not None and cancel_event.is_set():
            raise RunFailure("Run cancelled by request.", "Cancelled before loading started.")

        self._stage(run_id, "loading", "Loading scheduling data from the database")

        if os.getenv("DJANGO_WORKER") == "1":
            os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
            import django

            django.setup()
            from timetable.services import (
                build_timetable_input_from_django,
                load_render_metadata_from_django,
            )

            timetable_input = build_timetable_input_from_django(config=config)
            metadata = load_render_metadata_from_django()
        else:
            with self.session_factory() as db:
                timetable_input = build_timetable_input_from_db(db, config)
                metadata = load_render_metadata(db)

        write_input_snapshot(timetable_input, self.files_dir(run_id) / "input_snapshot.json")

        sessions = len(timetable_input.sessions)
        self._update(run_id, session_count=sessions)

        if cancel_event is not None and cancel_event.is_set():
            raise RunFailure(
                "Run cancelled by request.", "Cancelled after loading, before solving."
            )

        if not sessions:
            raise RunFailure(
                "There are no active teaching assignments to schedule.",
                "Import a data workbook on the Import page (or add assignments on the "
                "Teaching assignments page), then start a new run.",
            )

        self._stage(
            run_id,
            "solving",
            f"Loaded {sessions} sessions and {len(timetable_input.rooms or ())} rooms; "
            f"running pre-solve checks and CP-SAT (up to {config.solver.max_time_seconds:g}s)",
        )

        try:
            result = solve(
                SchedulingProblem(timetable_input=timetable_input),
                config,
                cancel_event=cancel_event,
            )
        except (PreSolveError, EmptyDomainsError) as exc:
            items = getattr(exc, "diagnostics", [])
            raise RunFailure(
                f"Pre-solve checks found {len(items) or 'some'} problem(s) that make the "
                "timetable impossible. Fix the data or relax the listed constraints.",
                str(exc),
            ) from exc
        except SolveCancelledError as exc:
            raise RunFailure(
                "Run cancelled by request before a feasible timetable was found.", str(exc)
            ) from exc
        except InfeasibleTimetableError as exc:
            if exc.status == "INFEASIBLE":
                summary = (
                    "CP-SAT proved that no timetable satisfies all hard constraints. "
                    "Relax one of the enabled optional hard constraints or change the data."
                )
            else:
                summary = (
                    f"CP-SAT found no timetable within the time limit (status {exc.status}). "
                    "Increase the time limit or relax constraints."
                )
            raise RunFailure(summary, str(exc)) from exc

        if cancel_event is not None and cancel_event.is_set():
            raise RunFailure(
                "Run cancelled by request.",
                "CP-SAT had already found a feasible timetable when the cancellation arrived; "
                "the run was stopped and the partial result was discarded. Start a new run.",
            )

        self._stage(
            run_id,
            "validating",
            f"Solver finished: {result.status}, objective {result.objective_value}, "
            f"{result.wall_time_seconds:.1f}s; validating and scoring",
        )

        data = _result_payload(result, timetable_input, config, metadata)

        self._stage(run_id, "exporting", "Writing CSV / Excel / JSON exports")
        files = _write_exports(data, config, timetable_input, self.files_dir(run_id))
        data.pop("_payload", None)
        return data, files, result


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


def _hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _group_parents(timetable_input: TimetableInput, metadata: tuple) -> dict[str, str | None]:
    _, group_metadata, *_ = metadata
    codes = {group_id: code for group_id, (code, _) in group_metadata.items()}
    return {
        codes[group_id]: codes.get(parent_id) if parent_id is not None else None
        for group_id, parent_id in (timetable_input.academic_group_parent_ids or {}).items()
        if group_id in codes
    }


def _result_payload(
    result: SolverResult,
    timetable_input: TimetableInput,
    config: TimetableConfig,
    metadata: tuple,
) -> dict:
    validation = validate_timetable(
        result.timetable,
        timetable_input.academic_group_parent_ids,
        timetable_input=timetable_input,
        config=config,
    )
    rows = build_score_report(result, timetable_input, config)
    metrics = headline_metrics(result.timetable, timetable_input, config)
    balance = assignment_balance_report(result, timetable_input, config)
    payload = score_report_payload(rows, result, metrics, balance)
    entries = view_entries_from_metadata(metadata, result.timetable)
    times = timetable_input.period_times or {}
    periods = timetable_input.periods_per_day

    return {
        "_payload": (payload, entries),
        "score_report": payload,
        "validation": {
            "is_valid": validation.is_valid,
            "conflicts": len(validation.conflicts),
            "violations": [
                {"reason": item.reason.value, "message": item.message}
                for item in validation.violations[:100]
            ],
        },
        "diagnostics": [str(item) for item in result.diagnostics],
        "calendar": {
            "days": [day.value for day in timetable_input.days],
            "periods": [
                {
                    "number": number,
                    "start": _hhmm(times[number][0]) if number in times else None,
                    "end": _hhmm(times[number][1]) if number in times else None,
                }
                for number in range(1, periods + 1)
            ],
            "lunch_after_period": timetable_input.lunch_after_period,
            "blocked_slots": [
                {"day": str(slot.day), "period": slot.period, "label": slot.label}
                for slot in config.calendar.blocked_slots
            ],
            "group_blocked_slots": group_block_rows(
                timetable_input,
                {group_id: code for group_id, (code, _) in metadata[1].items()},
                config.hard.group_blocked_slots.enabled,
            ),
        },
        "group_parents": _group_parents(timetable_input, metadata),
        "entries": [
            {
                "session_id": entry.session_id,
                "day": entry.day.value,
                "start_period": entry.start_period,
                "end_period": entry.end_period,
                "subject": entry.subject_name,
                "course_code": entry.course_code,
                "course_name": entry.course_name,
                "group_code": entry.academic_group_code,
                "group_name": entry.academic_group_name,
                "faculty": entry.faculty_name,
                "faculty_code": entry.faculty_code,
                "faculty_designation": entry.faculty_designation,
                "room": entry.room_name,
            }
            for entry in entries
        ],
    }


def _available_export_files(output_dir: Path) -> list[str]:
    return [name for name in EXPORT_FILES if (output_dir / name).exists()]


def _write_exports(data, config, timetable_input, output_dir: Path) -> list[str]:
    payload, entries = data["_payload"]

    output_dir.mkdir(parents=True, exist_ok=True)
    write_score_report(payload, output_dir / "score_report.json")
    export_timetable_csv(entries, output_dir / "timetable_master.csv")
    export_all(
        entries,
        output_dir,
        calendar=calendar_from_input(
            timetable_input,
            config.calendar.blocked_slots,
            data["calendar"]["group_blocked_slots"],
        ),
        group_parents=data["group_parents"],
        summary_rows=summary_sheet_rows(payload),
    )
    return _available_export_files(output_dir)


@lru_cache
def _default_run_manager() -> RunManager:
    return RunManager(get_session_factory(), Path(settings.output_dir))


def get_run_manager() -> RunManager:
    """FastAPI dependency; tests override it with an isolated manager."""

    return _default_run_manager()


# ---------------------------------------------------------------------------
# Config routes
# ---------------------------------------------------------------------------


def _config_payload(config: TimetableConfig) -> dict:
    return {
        "config": config.model_dump(mode="json"),
        "summary": config.summary_lines(),
        "enabled_optional_hard_constraints": config.enabled_optional_hard_constraints(),
    }


STAFF = [Depends(require_staff)]


@router.get("/config", dependencies=STAFF)
def get_config(config: TimetableConfig = Depends(get_timetable_config)) -> dict:
    return _config_payload(config)


@router.get("/config/schema", dependencies=STAFF)
def get_config_schema() -> dict:
    """JSON schema of the config; drives the editor in the web UI."""

    return TimetableConfig.model_json_schema()


@router.put("/config", dependencies=STAFF)
def update_config(
    payload: Annotated[dict, Body()],
    store: ConfigStore = Depends(get_config_store),
) -> dict:
    try:
        config = TimetableConfig.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=[
                {"loc": ["body", *error["loc"]], "msg": error["msg"]}
                for error in exc.errors(include_url=False)
            ],
        ) from exc
    saved = store.save(config)
    logger.info("Timetable configuration updated (%s)", store.path)
    return _config_payload(saved)


@router.post("/config/reset", dependencies=STAFF)
def reset_config(store: ConfigStore = Depends(get_config_store)) -> dict:
    logger.info("Timetable configuration reset to defaults (%s)", store.path)
    return _config_payload(store.reset())


# ---------------------------------------------------------------------------
# Run routes
#
# Staff see and manage every run. Faculty see succeeded runs only, and
# within them only their own sessions (no logs, scores or export files).
# ---------------------------------------------------------------------------


def _session(manager: RunManager) -> Session:
    return manager.session_factory()


def _get_run_or_404(db: Session, run_id: str) -> TimetableRun:
    run = db.get(TimetableRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    return run


def _own_faculty(db: Session, user: User) -> Faculty:
    member = None
    if user.faculty_employee_id:
        member = db.scalar(select(Faculty).where(Faculty.employee_id == user.faculty_employee_id))
    if member is None:
        raise HTTPException(
            status_code=403,
            detail="Your account is not linked to a faculty member; ask an administrator",
        )
    return member


def _own_rows(result: dict, member: Faculty) -> list[dict]:
    """Entries of one faculty member (older runs lack employee IDs: match by name)."""

    return [
        row
        for row in result.get("entries", [])
        if row.get("faculty_code") == member.employee_id
        or (not row.get("faculty_code") and row.get("faculty") == member.name)
    ]


def _faculty_detail(run: TimetableRun, member: Faculty) -> dict:
    result = json.loads(run.result_json) if run.result_json else {}
    summary = {**run_summary(run), "error": None}
    return {
        **summary,
        "error_detail": None,
        "log": "",
        "files": [],
        "result": {
            "scope": "faculty",
            "calendar": result.get("calendar", {}),
            "group_parents": {},
            "entries": _own_rows(result, member),
        },
    }


@router.get("/runs")
def list_runs(
    status_filter: str | None = None,
    limit: int = 100,
    manager: RunManager = Depends(get_run_manager),
    user: User = Depends(get_current_user),
) -> list[dict]:
    with _session(manager) as db:
        stmt = select(TimetableRun).order_by(TimetableRun.started_at.desc()).limit(limit)
        if not is_staff(user):
            stmt = stmt.where(TimetableRun.status == "succeeded", TimetableRun.published.is_(True))
        elif status_filter:
            stmt = stmt.where(TimetableRun.status == status_filter)
        runs = [run_summary(run) for run in db.scalars(stmt).all()]
    if not is_staff(user):
        runs = [{**run, "error": None} for run in runs]
    return runs


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED, dependencies=STAFF)
def start_run(
    payload: RunRequest | None = None,
    config: TimetableConfig = Depends(get_timetable_config),
    manager: RunManager = Depends(get_run_manager),
) -> dict:
    if payload is not None and payload.max_time_seconds is not None:
        config = config.model_copy(
            update={
                "solver": config.solver.model_copy(
                    update={"max_time_seconds": payload.max_time_seconds}
                )
            }
        )
    return run_summary(manager.start(config))


@router.get("/runs/{run_id}")
def get_run(
    run_id: str,
    manager: RunManager = Depends(get_run_manager),
    user: User = Depends(get_current_user),
) -> dict:
    with _session(manager) as db:
        run = _get_run_or_404(db, run_id)
        if is_staff(user):
            return run_detail(run)
        if run.status != "succeeded" or not run.published:
            raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
        return _faculty_detail(run, _own_faculty(db, user))


@router.post("/runs/{run_id}/publish", dependencies=STAFF)
def publish_run(run_id: str, manager: RunManager = Depends(get_run_manager)) -> dict:
    return run_summary(manager.publish(run_id))


@router.post("/runs/{run_id}/unpublish", dependencies=STAFF)
def unpublish_run(run_id: str, manager: RunManager = Depends(get_run_manager)) -> dict:
    return run_summary(manager.unpublish(run_id))


@router.post("/runs/{run_id}/edit", status_code=status.HTTP_201_CREATED, dependencies=STAFF)
def edit_run(
    run_id: str,
    payload: EditRunRequest,
    manager: RunManager = Depends(get_run_manager),
) -> dict:
    return run_detail(manager.create_edited_run(run_id, payload.edits))


@router.post("/runs/{run_id}/cancel", dependencies=STAFF)
def cancel_run(run_id: str, manager: RunManager = Depends(get_run_manager)) -> dict:
    return run_summary(manager.cancel(run_id))


@router.delete("/runs/{run_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=STAFF)
def delete_run(run_id: str, manager: RunManager = Depends(get_run_manager)) -> None:
    with _session(manager) as db:
        run = _get_run_or_404(db, run_id)
        if run.status == "running":
            raise HTTPException(status_code=409, detail="A running run cannot be deleted")
        db.delete(run)
        db.commit()

    directory = manager.files_dir(run_id)
    for name in EXPORT_FILES:
        (directory / name).unlink(missing_ok=True)
    if directory.exists() and not any(directory.iterdir()):
        directory.rmdir()


@router.get("/runs/{run_id}/files/{name}", dependencies=STAFF)
def download_run_file(
    run_id: str,
    name: str,
    manager: RunManager = Depends(get_run_manager),
) -> FileResponse:
    with _session(manager) as db:
        run = db.get(TimetableRun, run_id)
        files = json.loads(run.files_json or "[]") if run is not None else []
    path = manager.files_dir(run_id) / name
    if name not in files or not path.exists():
        raise HTTPException(status_code=404, detail="File not found")
    return FileResponse(path, filename=name)


def _filename_part(text: str) -> str:
    cleaned = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in text)
    return cleaned.strip("_")[:60] or "all"


@router.get("/runs/{run_id}/pdf")
def run_pdf(
    run_id: str,
    by: Literal["group", "faculty", "room"] = "group",
    entity: Annotated[list[str] | None, Query()] = None,
    download: bool = False,
    manager: RunManager = Depends(get_run_manager),
    user: User = Depends(get_current_user),
) -> Response:
    """Printable PDF: one A4 landscape page per group, faculty member or room.

    ``entity`` (repeatable) limits it to those keys: group codes, faculty
    employee IDs or room codes. Without it every entity of the view is
    included. Faculty users can only print their own timetable.
    """

    with _session(manager) as db:
        run = _get_run_or_404(db, run_id)
        if run.status != "succeeded" or not run.result_json:
            raise HTTPException(status_code=409, detail="Only succeeded runs can be printed")
        result = json.loads(run.result_json)
        rows = result.get("entries", [])

        if not is_staff(user):
            member = _own_faculty(db, user)
            rows = _own_rows(result, member)
            own = {member.employee_id, member.name}
            if by != "faculty" or (entity and not set(entity) <= own):
                raise HTTPException(status_code=403, detail="You can only print your own timetable")
            entity = None

    entries = entries_from_payload(rows)
    calendar = calendar_from_payload(result.get("calendar", {}))
    pdf = timetable_pdf(
        entries,
        calendar,
        by=by,
        keys=entity,
        group_parents=result.get("group_parents") or {},
        footer=f"Run {run.id} · generated {run.started_at:%d %b %Y %H:%M} UTC",
    )
    name = f"timetable_{by}_{_filename_part('-'.join(entity) if entity else 'all')}_{run.id}.pdf"
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf,
        media_type="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{name}"'},
    )
