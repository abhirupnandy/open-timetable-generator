import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.data_io.importer import import_workbook
from app.data_io.workbook import build_workbook, workbook_bytes
from tests.conftest import run_alembic, upgrade_schema


def test_alembic_upgrade_downgrade_restore(postgres_schema):
    with postgres_schema() as (database_url, engine):
        upgrade_schema(database_url)
        result = run_alembic(database_url, "downgrade", "base")
        assert result.returncode == 0, result.stderr
        with engine.connect() as db:
            assert not db.execute(text("""
                SELECT t.typname FROM pg_type t JOIN pg_namespace n ON t.typnamespace = n.oid
                WHERE n.nspname = current_schema() AND t.typtype = 'e'
            """)).all()
        upgrade_schema(database_url)


def test_upgrade_keeps_latest_publication_and_enforces_uniqueness(postgres_schema):
    with postgres_schema() as (database_url, engine):
        result = run_alembic(database_url, "upgrade", "0011_single_active_run")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            db.execute(
                text("""
                    INSERT INTO timetable_runs (
                        id, status, stage, started_at, elapsed_seconds, max_time_seconds,
                        session_count, log, files_json, published
                    ) VALUES (:id, 'succeeded', 'done', CAST(:date AS timestamptz),
                              0, 5, 0, '', '[]', true)
                """),
                [{"id": "old", "date": "2026-01-01"}, {"id": "new", "date": "2026-01-02"}],
            )

        upgrade_schema(database_url)
        with engine.connect() as db:
            assert db.execute(text("SELECT id FROM timetable_runs WHERE published")).all() == [
                ("new",)
            ]
            with pytest.raises(IntegrityError):
                db.execute(text("UPDATE timetable_runs SET published = true WHERE id = 'old'"))


def test_json_migration_preserves_stored_values(postgres_schema):
    with postgres_schema() as (database_url, engine):
        result = run_alembic(database_url, "upgrade", "0015_student_profiles")
        assert result.returncode == 0, result.stderr
        with engine.begin() as db:
            db.execute(text("""
                INSERT INTO timetable_runs (
                    id, status, stage, started_at, elapsed_seconds, max_time_seconds,
                    session_count, log, files_json, result_json,
                    cancel_requested, published, is_edited
                ) VALUES (
                    'stored', 'succeeded', 'done', now(), 0, 5, 0, '',
                    '["timetable_master.csv"]', '{"entries":[]}', false, false, false
                )
            """))

        upgrade_schema(database_url)
        with engine.connect() as db:
            payload = db.execute(text("SELECT files_json, result_json FROM timetable_runs")).one()
            files, result = payload
            assert files == ["timetable_master.csv"]
            assert result == {"entries": []}


def test_subject_ownership_migration_preserves_existing_assignments(postgres_schema):
    with postgres_schema() as (database_url, engine):
        upgrade_schema(database_url)
        with Session(engine) as db:
            assert import_workbook(db, workbook_bytes(build_workbook(examples=True))).ok

        def assigned_subjects():
            with engine.connect() as db:
                return db.execute(text(
                    "SELECT a.id, s.code FROM teaching_assignments a JOIN subjects s "
                    "ON a.subject_id = s.id ORDER BY a.id"
                )).all()

        original = assigned_subjects()
        assert original
        for args in (("downgrade", "0012_single_published_run"), ("upgrade", "head")):
            result = run_alembic(database_url, *args)
            assert result.returncode == 0, result.stderr
            assert assigned_subjects() == original
