import os
import subprocess
from pathlib import Path


def run_alembic(db_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{db_path}"}
    return subprocess.run(
        ["alembic", "-c", str(Path("alembic.ini").resolve()), *args],
        cwd=Path.cwd(),
        env=env,
        capture_output=True,
        text=True,
    )


def test_alembic_upgrade_downgrade_restore(tmp_path):
    db_path = tmp_path / "migration.db"
    result = run_alembic(db_path, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    result = run_alembic(db_path, "downgrade", "-1")
    assert result.returncode == 0, result.stderr
    result = run_alembic(db_path, "upgrade", "head")
    assert result.returncode == 0, result.stderr


def test_upgrade_keeps_latest_publication_and_enforces_uniqueness(tmp_path):
    import sqlite3

    import pytest

    db_path = tmp_path / "published.db"
    result = run_alembic(db_path, "upgrade", "0011_single_active_run")
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(db_path) as db:
        db.executemany(
            """
            INSERT INTO timetable_runs (
                id, status, stage, started_at, elapsed_seconds, max_time_seconds,
                session_count, log, files_json, published
            ) VALUES (?, 'succeeded', 'done', ?, 0, 5, 0, '', '[]', true)
            """,
            [("old", "2026-01-01"), ("new", "2026-01-02")],
        )

    result = run_alembic(db_path, "upgrade", "head")
    assert result.returncode == 0, result.stderr
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT id FROM timetable_runs WHERE published").fetchall() == [("new",)]
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE timetable_runs SET published = true WHERE id = 'old'")


def test_subject_ownership_migration_preserves_existing_assignments(tmp_path):
    import sqlite3

    from app.data_io.importer import import_workbook
    from app.data_io.workbook import build_workbook, workbook_bytes
    from tests.conftest import _migrated_sqlite_factory

    db_path = tmp_path / "subjects.db"
    factory = _migrated_sqlite_factory(db_path)
    with factory() as db:
        assert import_workbook(db, workbook_bytes(build_workbook(examples=True))).ok

    def assigned_subjects():
        with sqlite3.connect(db_path) as db:
            return db.execute(
                "SELECT a.id, s.code FROM teaching_assignments a JOIN subjects s "
                "ON a.subject_id = s.id ORDER BY a.id"
            ).fetchall()

    original = assigned_subjects()
    assert original
    for args in (("downgrade", "0012_single_published_run"), ("upgrade", "head")):
        result = run_alembic(db_path, *args)
        assert result.returncode == 0, result.stderr
        assert assigned_subjects() == original
