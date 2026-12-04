"""Django-owned run lifecycle service backed by the existing worker process."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings as django_settings
from django.db import transaction

from app.core.timetable_config import TimetableConfig
from app.domain.conflicts import conflicts_in_entries
from records.models import Faculty, Room

from .models import TimetableRun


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
        return True

    def recover_interrupted_runs(self) -> None:
        now = datetime.now(UTC)
        for run in TimetableRun.objects.filter(status="running"):
            if self._pid_alive(run.pid):
                continue
            run.status = "failed"
            run.error_summary = "The server stopped while this run was in progress."
            run.error_detail = (
                "The run was interrupted (server restart or crash) during "
                f"stage '{run.stage}'. Start a new run."
            )
            run.finished_at = now
            run.log = (run.log or "") + "Interrupted by server restart\n"
            run.save(
                update_fields=["status", "error_summary", "error_detail", "finished_at", "log"]
            )

    def files_dir(self, run_id: str) -> Path:
        return self.output_dir / "runs" / run_id

    def start(self, config: TimetableConfig) -> TimetableRun:
        with transaction.atomic():
            active = (
                TimetableRun.objects.select_for_update()
                .filter(status="running")
                .first()
            )
            if active is not None:
                raise RunServiceError(
                    f"Run {active.id} is still in progress; wait for it to finish"
                )
            now = datetime.now(UTC)
            run = TimetableRun.objects.create(
                id=uuid.uuid4().hex[:12], status="running", stage="queued", started_at=now,
                max_time_seconds=config.solver.max_time_seconds, elapsed_seconds=0.0,
                session_count=0, cancel_requested=False, published=False, is_edited=False,
                log=f"{now:%Y-%m-%d %H:%M:%S} Run requested\n", files_json=[],
            )
        run_dir = self.files_dir(run.id)
        run_dir.mkdir(parents=True, exist_ok=True)
        config_path = run_dir / "config_snapshot.json"
        config_path.write_text(config.model_dump_json())
        env = {
            **os.environ,
            "DATABASE_URL": str(django_settings.DATABASE_URL),
            "OUTPUT_DIR": str(self.output_dir),
            "DJANGO_WORKER": "1",
        }
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", "app.solver_worker", run.id, str(config_path)],
                cwd=str(Path(__file__).resolve().parents[1]), env=env,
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
        run.pid = process.pid
        return run

    def cancel(self, run_id: str) -> TimetableRun:
        run = TimetableRun.objects.filter(id=run_id).first()
        if run is None:
            raise RunServiceError(f"Run {run_id} not found", 404)
        if run.status != "running":
            raise RunServiceError(f"Run {run_id} is not running")
        run.cancel_requested = True
        run.log = (run.log or "") + "Cancellation requested\n"
        run.save(update_fields=["cancel_requested", "log"])
        if run.pid:
            try:
                os.kill(run.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        return run

    def publish(self, run_id: str, published: bool = True) -> TimetableRun:
        run = TimetableRun.objects.filter(id=run_id).first()
        if run is None:
            raise RunServiceError(f"Run {run_id} not found", 404)
        if published and run.status != "succeeded":
            raise RunServiceError("Only a succeeded run can be published")
        with transaction.atomic():
            if published:
                TimetableRun.objects.filter(published=True).update(published=False)
            run.published = published
            run.save(update_fields=["published"])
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

    def edit(self, run_id: str, edits: list[dict]) -> TimetableRun:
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
        rooms = {room.code: room for room in Room.objects.all()}
        faculty = {member.employee_id: member for member in Faculty.objects.all()}
        for edit in edits:
            entry = entries_by_id.get(edit["session_id"])
            if entry is None:
                raise RunServiceError(f"Session {edit['session_id']} is not in run {run_id}", 404)
            room_code = edit.get("room")
            faculty_code = edit.get("faculty_code")
            if room_code is not None and room_code not in rooms:
                raise RunServiceError(f"Unknown room code {room_code!r}", 422)
            if faculty_code is not None and faculty_code not in faculty:
                raise RunServiceError(f"Unknown faculty code {faculty_code!r}", 422)
            duration = entry["end_period"] - entry["start_period"]
            entry.update(
                day=edit["day"],
                start_period=edit["start_period"],
                end_period=edit["start_period"] + duration,
                room=rooms[room_code].name if room_code is not None else None,
            )
            if faculty_code is not None:
                member = faculty[faculty_code]
                entry.update(
                    faculty=member.name,
                    faculty_code=member.employee_id,
                    faculty_designation=member.designation,
                )
        violations = conflicts_in_entries(list(entries_by_id.values()))
        result["validation"] = {
            "is_valid": not violations,
            "conflicts": len(violations),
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
                None if not violations
                else f"{len(violations)} scheduling conflict(s) introduced by manual edit."
            ),
            log=f"Derived from run {run_id} via manual edit\n",
            result_json=result,
            files_json=[],
            published=False,
            source_run_id=run_id,
            is_edited=True,
        )
        source_dir = self.files_dir(run_id)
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
