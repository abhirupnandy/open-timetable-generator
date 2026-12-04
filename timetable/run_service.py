"""Django-owned run lifecycle service backed by the existing worker process."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from django.conf import settings as django_settings
from django.db import IntegrityError, transaction
from django.db.models import Value
from django.db.models.functions import Concat

from accounts.scope import scope_queryset
from app.core.timetable_config import TimetableConfig, load_timetable_config
from app.domain.placement import SessionPlacement
from app.domain.room_assignment import RoomAssignment
from app.domain.schedule import Timetable
from app.domain.timetable import Day
from app.domain.validator import validate_timetable
from records.models import Faculty, Room

from .exports import scoped_result
from .models import TimetableRun
from .services import build_timetable_input_from_django, load_render_metadata_from_django


class RunServiceError(Exception):
    def __init__(self, detail: str, status_code: int = 409):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


def run_payload(run: TimetableRun) -> dict:
    files = run.files_json or []
    if isinstance(files, str):
        import json

        files = json.loads(files)
    return {
        "id": run.id,
        "status": run.status,
        "stage": run.stage,
        "started_at": run.started_at.isoformat(),
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "elapsed_seconds": run.elapsed_seconds,
        "max_time_seconds": run.max_time_seconds,
        "session_count": run.session_count,
        "total_weighted_penalty": run.total_weighted_penalty,
        "solver_status": run.solver_status,
        "error": run.error_summary,
        "cancel_requested": run.cancel_requested,
        "published": run.published,
        "source_run_id": run.source_run_id,
        "is_edited": run.is_edited,
        "files": files,
    }


class DjangoRunService:
    def __init__(self) -> None:
        self.output_dir = Path(django_settings.OUTPUT_DIR)
        self.recover_interrupted_runs()

    @staticmethod
    def _pid_alive(pid: int | None) -> bool:
        if not pid:
            return False
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        # A child may have exited before its parent collected the exit status.
        try:
            state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        except (OSError, IndexError):
            return True
        return state != "Z"

    @classmethod
    def recover_interrupted_runs(cls, run_id: str | None = None) -> None:
        now = datetime.now(UTC)
        running = TimetableRun.objects.filter(status="running")
        if run_id is not None:
            running = running.filter(id=run_id)
        for run in running:
            if cls._pid_alive(run.pid):
                continue
            if run.pid is None and now - run.started_at < timedelta(minutes=1):
                continue
            TimetableRun.objects.filter(id=run.id, status="running", pid=run.pid).update(
                status="failed",
                stage="failed",
                error_summary="The solver worker stopped while this run was in progress.",
                error_detail=f"The worker stopped during stage '{run.stage}'. Start a new run.",
                finished_at=now,
                log=(run.log or "") + "Solver worker stopped unexpectedly\n",
            )

    def files_dir(self, run_id: str) -> Path:
        return self.output_dir / "runs" / run_id

    def start(self, config: TimetableConfig) -> TimetableRun:
        self.recover_interrupted_runs()
        now = datetime.now(UTC)
        try:
            with transaction.atomic():
                run = TimetableRun.objects.create(
                    id=uuid.uuid4().hex[:12],
                    status="running",
                    stage="queued",
                    started_at=now,
                    max_time_seconds=config.solver.max_time_seconds,
                    elapsed_seconds=0.0,
                    session_count=0,
                    cancel_requested=False,
                    published=False,
                    is_edited=False,
                    log=f"{now:%Y-%m-%d %H:%M:%S} Run requested\n",
                    files_json=[],
                )
        except IntegrityError as exc:
            # The database arbitrates concurrent claims, including when the table is empty.
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            if constraint != "uq_timetable_runs_running" and (
                "UNIQUE constraint failed: timetable_runs.status" not in str(exc)
            ):
                raise
            raise RunServiceError("A timetable run is already in progress") from exc

        try:
            run_dir = self.files_dir(run.id)
            run_dir.mkdir(parents=True, exist_ok=True)
            config_path = run_dir / "config_snapshot.json"
            config_path.write_text(config.model_dump_json(), encoding="utf-8")
            env = {
                **os.environ,
                "DATABASE_URL": str(django_settings.DATABASE_URL),
                "OUTPUT_DIR": str(self.output_dir),
                "DJANGO_WORKER": "1",
            }
            process = subprocess.Popen(
                [sys.executable, "-m", "app.solver_worker", run.id, str(config_path)],
                cwd=str(Path(__file__).resolve().parents[1]),
                env=env,
            )
        except OSError as exc:
            failed_at = datetime.now(UTC)
            TimetableRun.objects.filter(id=run.id).update(
                status="failed",
                stage="failed",
                finished_at=failed_at,
                error_summary="The solver worker could not be started.",
                error_detail=str(exc),
                log=(run.log or "") + f"Worker launch failed: {exc}\n",
            )
            raise RunServiceError("The solver worker could not be started") from exc
        TimetableRun.objects.filter(id=run.id).update(pid=process.pid)
        run.refresh_from_db()
        if run.cancel_requested and run.status == "running" and run.stage != "queued":
            try:
                process.send_signal(signal.SIGTERM)
            except ProcessLookupError:
                pass
        return run

    def cancel(self, run_id: str) -> TimetableRun:
        run = TimetableRun.objects.filter(id=run_id).first()
        if run is None:
            raise RunServiceError(f"Run {run_id} not found", 404)
        if run.status != "running":
            raise RunServiceError(f"Run {run_id} is not running")
        updated = TimetableRun.objects.filter(id=run_id, status="running").update(
            cancel_requested=True,
            log=Concat("log", Value("Cancellation requested\n")),
        )
        if not updated:
            raise RunServiceError(f"Run {run_id} is not running")
        run.refresh_from_db()
        if run.status == "running" and run.pid and run.stage != "queued":
            try:
                os.kill(run.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return run

    def publish(self, run_id: str, published: bool = True) -> TimetableRun:
        run = TimetableRun.objects.filter(id=run_id).first()
        if run is None:
            raise RunServiceError(f"Run {run_id} not found", 404)
        if published:
            if run.status != "succeeded":
                raise RunServiceError("Only a succeeded run can be published")
            result = run.result_json or {}
            if isinstance(result, str):
                result = json.loads(result)
            if result.get("validation", {}).get("is_valid") is False:
                raise RunServiceError("This timetable has hard constraint violations")
            if run.is_edited:
                rooms = {room.code: room for room in Room.objects.filter(is_active=True)}
                faculty = {
                    member.employee_id: member for member in Faculty.objects.filter(is_active=True)
                }
                validation, _ = self._validate_edited_result(run.id, result, rooms, faculty)
                if not validation.is_valid:
                    raise RunServiceError("This timetable has hard constraint violations")
                run.result_json = result
        try:
            with transaction.atomic():
                if published:
                    TimetableRun.objects.filter(published=True).exclude(id=run_id).update(
                        published=False
                    )
                run.published = published
                fields = ["published"]
                if published and run.is_edited:
                    fields.append("result_json")
                run.save(update_fields=fields)
        except IntegrityError as exc:
            constraint = getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None)
            if constraint != "uq_timetable_runs_published" and (
                "UNIQUE constraint failed: timetable_runs.published" not in str(exc)
            ):
                raise
            raise RunServiceError(
                "Another timetable was published concurrently. Try again."
            ) from exc
        return run

    def delete(self, run_id: str) -> None:
        run = TimetableRun.objects.filter(id=run_id).first()
        if run is None:
            raise RunServiceError(f"Run {run_id} not found", 404)
        if run.status == "running":
            raise RunServiceError("A running run cannot be deleted")
        run.delete()
        directory = self.files_dir(run_id)
        if directory.exists():
            for path in directory.iterdir():
                if path.is_file():
                    path.unlink()
            directory.rmdir()

    def _validate_edited_result(self, run_id, result, rooms, faculty):
        rooms_by_name = {}
        for room in rooms.values():
            rooms_by_name[room.name] = room if room.name not in rooms_by_name else None
        config_path = self.files_dir(run_id) / "config_snapshot.json"
        config = (
            TimetableConfig.model_validate_json(config_path.read_bytes())
            if config_path.is_file()
            else load_timetable_config()
        )
        original_input = build_timetable_input_from_django(config=config)
        sessions = {item.id: item for item in original_input.sessions}
        domain_rooms = {room.id: room for room in original_input.rooms or ()}
        subjects, groups, _, _, courses, _ = load_render_metadata_from_django()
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
                raise RunServiceError("Scheduling data changed. Generate a new run before editing.")
            try:
                day = Day(entry["day"])
            except ValueError as exc:
                raise RunServiceError("Invalid timetable day", 422) from exc
            if calendar.get("days") and day.value not in calendar["days"]:
                raise RunServiceError("The selected day is outside the run calendar", 422)
            if calendar.get("periods") and entry["end_period"] > len(calendar["periods"]):
                raise RunServiceError("The selected period is outside the run calendar", 422)
            if entry["end_period"] - entry["start_period"] + 1 != session.duration_periods:
                raise RunServiceError(
                    "Session duration changed. Generate a new run before editing."
                )
            placement = SessionPlacement(
                replace(session, faculty_id=member.id), day, entry["start_period"]
            )
            placements.append(placement)
            if room_value := entry.get("room"):
                room = rooms.get(room_value) or rooms_by_name.get(room_value)
                if room is None:
                    raise RunServiceError("A room changed. Generate a new run before editing.")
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
        return validation, violations

    def edit(self, run_id: str, edits: list[dict], *, user) -> TimetableRun:
        source = TimetableRun.objects.filter(id=run_id).first()
        if source is None:
            raise RunServiceError(f"Run {run_id} not found", 404)
        if source.status != "succeeded" or not source.result_json:
            raise RunServiceError("Only a succeeded run with a result can be edited")
        result = (
            source.result_json
            if isinstance(source.result_json, dict)
            else json.loads(source.result_json)
        )
        entries_by_id = {entry["session_id"]: entry for entry in result.get("entries", [])}
        editable_ids = {entry["session_id"] for entry in scoped_result(user, result)["entries"]}
        if any(edit["session_id"] not in editable_ids for edit in edits):
            raise RunServiceError("One or more sessions are outside your timetable scope", 403)

        rooms = {room.code: room for room in Room.objects.filter(is_active=True)}
        faculty = {member.employee_id: member for member in Faculty.objects.filter(is_active=True)}
        allowed_faculty = set(
            scope_queryset(Faculty.objects.filter(is_active=True), user).values_list(
                "employee_id", flat=True
            )
        )
        for edit in edits:
            entry = entries_by_id[edit["session_id"]]
            room_code = edit.get("room")
            faculty_code = edit.get("faculty_code")
            if room_code is not None and room_code not in rooms:
                raise RunServiceError(f"Unknown room code {room_code!r}", 422)
            if faculty_code is not None and faculty_code != entry.get("faculty_code"):
                if faculty_code not in allowed_faculty:
                    raise RunServiceError("Replacement faculty is outside your scope", 422)
                member = faculty[faculty_code]
                entry.update(
                    faculty=member.name,
                    faculty_code=member.employee_id,
                    faculty_designation=member.designation,
                )
            duration = entry["end_period"] - entry["start_period"]
            entry.update(
                day=edit["day"],
                start_period=edit["start_period"],
                end_period=edit["start_period"] + duration,
                room=room_code,
            )

        validation, violations = self._validate_edited_result(run_id, result, rooms, faculty)
        source_dir = self.files_dir(run_id)
        result.pop("score_report", None)
        result.pop("diagnostics", None)
        result["validation"] = {
            "is_valid": validation.is_valid,
            "conflicts": len(validation.conflicts),
            "violations": violations,
        }
        now = datetime.now(UTC)
        new_id = uuid.uuid4().hex[:12]
        new_run = TimetableRun.objects.create(
            id=new_id,
            status="succeeded" if not violations else "failed",
            stage="done",
            started_at=now,
            finished_at=now,
            elapsed_seconds=0.0,
            max_time_seconds=source.max_time_seconds,
            session_count=source.session_count,
            solver_status=source.solver_status,
            cancel_requested=False,
            error_summary=(
                None
                if not violations
                else f"{len(violations)} hard-rule failure(s) in the edited timetable."
            ),
            log=f"Derived from run {run_id} via manual edit\n",
            result_json=result,
            files_json=[],
            published=False,
            source_run_id=run_id,
            is_edited=True,
        )
        new_dir = self.files_dir(new_id)
        new_dir.mkdir(parents=True, exist_ok=True)
        carried = []
        for name in ("config_snapshot.json", "input_snapshot.json"):
            source_path = source_dir / name
            if source_path.exists():
                (new_dir / name).write_bytes(source_path.read_bytes())
                carried.append(name)
        if carried:
            new_run.files_json = carried
            new_run.save(update_fields=["files_json"])
        return new_run
