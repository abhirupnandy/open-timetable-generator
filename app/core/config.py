from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    app_name: str = "Open Timetable Generator"
    app_version: str = "0.1.0"
    debug: bool = True
    database_url: str
    test_database_url: str | None = None
    timetable_config_path: str = "config/timetable.toml"
    output_dir: str = "output"
    log_level: str = "INFO"

    # Authentication. Without SECRET_KEY a random key is generated once and
    # stored in ``secret_key_file``.
    secret_key: str | None = None
    secret_key_file: str = "data/.secret_key"
    session_hours: int = 12
    cookie_secure: bool = False  # set TRUE when served over HTTPS
    keycloak_issuer: str = ""
    keycloak_client_id: str = "timetable-portal"
    keycloak_api_audience: str = "timetable-api"

    # Optional SMTP settings used only when an administrator explicitly asks
    # the system to email generated faculty credentials.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_use_tls: bool = True

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @field_validator("database_url", "test_database_url")
    @classmethod
    def _validate_database_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            url = make_url(value)
        except (ArgumentError, ValueError):
            raise ValueError("DATABASE_URL must be a valid PostgreSQL URL") from None
        postgres_drivers = {"postgresql", "postgres", "postgresql+psycopg"}
        if url.drivername not in postgres_drivers or not url.database:
            raise ValueError("DATABASE_URL must point to a PostgreSQL database")
        return url.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
