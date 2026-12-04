import json
import os
import threading
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
django = pytest.importorskip("django")
django.setup()

from django.test import override_settings  # noqa: E402

from app.core.timetable_config import TimetableConfig  # noqa: E402
from app.data_io.workbook import build_workbook, workbook_bytes  # noqa: E402
from app.django_worker import execute_run  # noqa: E402
from records.models import TeachingAssignment  # noqa: E402
from timetable.django_workbook import import_workbook_django  # noqa: E402
from timetable.models import TimetableRun  # noqa: E402
from timetable.run_service import DjangoRunService, RunServiceError  # noqa: E402


def test_config_write_failure_releases_active_run_slot(django_database, tmp_path, monkeypatch):
    config = TimetableConfig()
    invalid_output = tmp_path / "file"
    invalid_output.touch()
    with override_settings(OUTPUT_DIR=invalid_output):
        with pytest.raises(RunServiceError, match="could not be started"):
            DjangoRunService().start(config)
    assert TimetableRun.objects.get().status == "failed"

    monkeypatch.setattr(
        "timetable.run_service.subprocess.Popen",
        lambda *_a, **_kw: SimpleNamespace(pid=os.getpid()),
    )
    with override_settings(OUTPUT_DIR=tmp_path):
        run = DjangoRunService().start(config)
        assert run.status == "running"
        with pytest.raises(RunServiceError, match="already in progress"):
            DjangoRunService().start(config)


def test_worker_stability_and_manual_room_edits(django_database, tmp_path):
    imported = import_workbook_django(workbook_bytes(build_workbook(examples=True)))
    assert imported.ok, imported.issues
    assignment = TeachingAssignment.objects.filter(mode="IN_PERSON").first()
    TeachingAssignment.objects.exclude(id=assignment.id).update(is_active=False)
    previous = tmp_path / "previous.csv"
    previous.write_text(
        f"Session ID,Day,Start Period,Room\nassignment:{assignment.id}:session:1,TUESDAY,1,ONLINE\n"
    )
    config = TimetableConfig.model_validate(
        {
            "soft": {
                "stability_vs_previous": {"enabled": True, "previous_timetable": str(previous)}
            },
            "solver": {"max_time_seconds": 5},
        }
    )
    source = TimetableRun.objects.create(
        id="source",
        status="running",
        stage="queued",
        started_at=datetime.now(UTC),
        elapsed_seconds=0,
        session_count=0,
        max_time_seconds=5,
    )
    execute_run(source.id, config, threading.Event(), tmp_path)
    source.refresh_from_db()
    assert source.status == "succeeded", source.error_detail
    snapshot = json.loads((tmp_path / "runs/source/input_snapshot.json").read_text())
    assert snapshot["previous_placements"][f"assignment:{assignment.id}:session:1"]["day"] == (
        "TUESDAY"
    )

    entry = source.result_json["entries"][0]
    assert entry["school_code"] == assignment.course.school.code
    edit = {
        "session_id": entry["session_id"],
        "day": entry["day"],
        "start_period": entry["start_period"],
        "room": entry["room"],
    }
    assert edit["room"]
    admin = SimpleNamespace(role="ADMIN", school_id=None)
    with override_settings(OUTPUT_DIR=tmp_path):
        service = DjangoRunService()
        edited = service.edit(source.id, [edit], user=admin)
        assert edited.status == "succeeded", edited.result_json["validation"]
        assert edited.result_json["entries"][0]["room"] == entry["room"]
        assert "score_report" not in edited.result_json
        assert service.publish(edited.id).published

        invalid = service.edit(source.id, [{**edit, "room": None}], user=admin)
        assert invalid.status == "failed"
        assert any(
            item["reason"] == "IN_PERSON_WITHOUT_ROOM"
            for item in invalid.result_json["validation"]["violations"]
        )
        with pytest.raises(RunServiceError, match="Only a succeeded run"):
            service.publish(invalid.id)


def test_cancellation_during_exports_prevents_success(django_database, tmp_path, monkeypatch):
    assert import_workbook_django(workbook_bytes(build_workbook(examples=True))).ok
    assignment = TeachingAssignment.objects.filter(mode="IN_PERSON").first()
    TeachingAssignment.objects.exclude(id=assignment.id).update(is_active=False)
    run = TimetableRun.objects.create(
        id="cancelled",
        status="running",
        stage="queued",
        started_at=datetime.now(UTC),
        elapsed_seconds=0,
        session_count=0,
        max_time_seconds=5,
    )

    def cancel_while_exporting(*args, **kwargs):
        TimetableRun.objects.filter(id=run.id).update(cancel_requested=True)

    monkeypatch.setattr("app.django_worker.export_all", cancel_while_exporting)
    config = TimetableConfig.model_validate({"solver": {"max_time_seconds": 5}})
    execute_run(run.id, config, threading.Event(), tmp_path)

    run.refresh_from_db()
    assert run.status == "failed"
    assert run.error_summary == "Run cancelled by request"
    assert run.result_json is None
    assert not run.files_json


@pytest.mark.parametrize(
    "path", ["/api/v1/timetable/runs", "/api/v1/timetable/runs/missing-worker"]
)
def test_polling_marks_interrupted_run_as_failed(django_database, path, monkeypatch):
    from django.test import Client

    run = TimetableRun.objects.create(
        id="missing-worker",
        status="running",
        stage="solving",
        pid=12345,
        started_at=datetime.now(UTC),
        elapsed_seconds=0,
        session_count=0,
        max_time_seconds=5,
    )
    admin = SimpleNamespace(role="ADMIN", school_id=None)
    monkeypatch.setattr("timetable.views._token_user", lambda request: admin)
    monkeypatch.setattr(DjangoRunService, "_pid_alive", staticmethod(lambda pid: False))

    response = Client().get(path)
    assert response.status_code == 200
    run.refresh_from_db()
    assert run.status == "failed"
    assert run.finished_at is not None
