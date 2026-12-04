import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.data_io.importer import import_workbook

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_WORKBOOK = ROOT / "samples" / "sample_data.xlsx"


def _migrated_sqlite_factory(path: Path) -> sessionmaker:
    """A SQLite database built by Alembic, which owns the real schema.

    ``Base.metadata.create_all`` is not enough: the importer also touches
    tables and columns (``room_allocations``, ``users.school_id``) that only
    the migrations and the Django mappings define.
    """

    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), "upgrade", "head"],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": f"sqlite:///{path}"},
        check=True,
        capture_output=True,
    )
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _foreign_keys(dbapi_connection, _record) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys=ON")

    return sessionmaker(bind=engine, class_=Session, expire_on_commit=False)


@pytest.fixture(scope="session")
def seeded_session_factory(tmp_path_factory) -> sessionmaker:
    """A temporary database loaded from ``samples/sample_data.xlsx``."""

    factory = _migrated_sqlite_factory(tmp_path_factory.mktemp("seeded") / "seeded.db")
    with factory() as db:
        result = import_workbook(db, SAMPLE_WORKBOOK.read_bytes())
    assert result.ok, result.issues
    return factory
