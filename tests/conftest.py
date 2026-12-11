import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

from app.core.config import settings
from app.data_io.importer import import_workbook

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_WORKBOOK = ROOT / "samples" / "sample_data.xlsx"


def run_alembic(database_url: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ROOT / "alembic.ini"), *args],
        cwd=ROOT,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
    )


def upgrade_schema(database_url: str) -> None:
    result = run_alembic(database_url, "upgrade", "head")
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="session")
def postgres_schema():
    """Allocate a schema with no fallback to other schemas in the test database."""
    if not settings.test_database_url:
        pytest.fail("Set TEST_DATABASE_URL to a dedicated PostgreSQL test database", pytrace=False)
    url = make_url(settings.test_database_url)
    app_url = make_url(settings.database_url)
    if (url.host, url.port or 5432, url.database) == (
        app_url.host, app_url.port or 5432, app_url.database
    ):
        pytest.fail("TEST_DATABASE_URL must point to a separate database", pytrace=False)
    admin = create_engine(url)

    @contextmanager
    def allocate():
        schema = f"test_{uuid4().hex}"
        options = f"{url.query.get('options', '')} -csearch_path={schema}".strip()
        scoped_url = url.update_query_dict({"options": options})
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))
        engine = create_engine(scoped_url)
        try:
            yield scoped_url.render_as_string(hide_password=False), engine
        finally:
            engine.dispose()
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))

    try:
        yield allocate
    finally:
        admin.dispose()


@pytest.fixture(scope="session")
def migrated_session_factory(postgres_schema):
    @contextmanager
    def allocate():
        with postgres_schema() as (database_url, engine):
            upgrade_schema(database_url)
            yield sessionmaker(bind=engine, class_=Session, expire_on_commit=False)

    return allocate


@pytest.fixture(scope="session")
def seeded_session_factory(migrated_session_factory):
    """An isolated schema loaded from samples/sample_data.xlsx."""
    with migrated_session_factory() as factory:
        with factory() as db:
            result = import_workbook(db, SAMPLE_WORKBOOK.read_bytes())
        assert result.ok, result.issues
        yield factory
