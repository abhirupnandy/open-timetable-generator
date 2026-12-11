import pytest
from django.db import connection
from django.test import override_settings

from django_project.settings import postgresql_connection_settings
from tests.conftest import upgrade_schema


@pytest.fixture(autouse=True)
def allowed_hosts():
    with override_settings(ALLOWED_HOSTS=["testserver", "localhost", "127.0.0.1"]):
        yield


@pytest.fixture
def django_database(postgres_schema, monkeypatch):
    with postgres_schema() as (database_url, _engine):
        upgrade_schema(database_url)
        connection.close()
        with monkeypatch.context() as patch, override_settings(DATABASE_URL=database_url):
            for key, value in postgresql_connection_settings(database_url).items():
                patch.setitem(connection.settings_dict, key, value)
            try:
                yield
            finally:
                connection.close()
