import pytest

from tests.conftest import _migrated_sqlite_factory


@pytest.fixture
def django_database(tmp_path):
    from django.db import connection

    database = tmp_path / "django.db"
    _migrated_sqlite_factory(database)
    connection.close()
    original = connection.settings_dict["NAME"]
    connection.settings_dict["NAME"] = str(database)
    try:
        yield
    finally:
        connection.close()
        connection.settings_dict["NAME"] = original
