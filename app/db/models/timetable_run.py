from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class TimetableRun(Base):
    """One solver run: status, progress log, error details and results."""

    __tablename__ = "timetable_runs"
    __table_args__ = (
        Index(
            "uq_timetable_runs_running", "status", unique=True,
            postgresql_where=text("status = 'running'"),
        ),
        Index(
            "uq_timetable_runs_published", "published", unique=True,
            postgresql_where=text("published"),
        ),
    )

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    executor: Mapped[str] = mapped_column(String(12), nullable=False, server_default="symfony")
    stage: Mapped[str] = mapped_column(String(40), nullable=False, default="queued")
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    elapsed_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    max_time_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    session_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    solver_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    total_weighted_penalty: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    log: Mapped[str] = mapped_column(Text, nullable=False, default="")
    result_json: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    files_json: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    pid: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)
    source_run_id: Mapped[str | None] = mapped_column(String(32), nullable=True, index=True)
    is_edited: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
