from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String, UniqueConstraint
from sqlalchemy import Enum as SQLEnum
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class UserRole(StrEnum):
    """ADMIN: everything incl. user accounts. COORDINATOR: all timetable work.
    FACULTY and STUDENT: read-only access to their own published timetable."""

    ADMIN = "ADMIN"
    COORDINATOR = "COORDINATOR"
    FACULTY = "FACULTY"
    STUDENT = "STUDENT"


class User(Base):
    """A login. Faculty accounts are linked to a faculty member by employee ID
    (not database ID) so the link survives re-importing the data workbook."""

    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("keycloak_issuer", "keycloak_subject", name="uq_users_keycloak_identity"),
        CheckConstraint(
            "(keycloak_issuer IS NULL) = (keycloak_subject IS NULL)",
            name="ck_users_keycloak_identity_pair",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    keycloak_issuer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    keycloak_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    role: Mapped[UserRole] = mapped_column(SQLEnum(UserRole, name="userrole"), nullable=False)
    faculty_employee_id: Mapped[str | None] = mapped_column(String(50), nullable=True, index=True)
    student_enrollment_number: Mapped[str | None] = mapped_column(String(50), nullable=True)
    school_id: Mapped[int | None] = mapped_column(
        ForeignKey("schools.id", ondelete="CASCADE"), nullable=True, index=True
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
