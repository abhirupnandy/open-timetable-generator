from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Student(Base):
    __tablename__ = "students"

    id: Mapped[int] = mapped_column(primary_key=True)
    enrollment_number: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str | None] = mapped_column(String(150))
    email: Mapped[str | None] = mapped_column(String(254))


class StudentGroupMembership(Base):
    __tablename__ = "student_group_memberships"
    __table_args__ = (
        UniqueConstraint("academic_group_id", "student_id", name="uq_student_group_membership"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    academic_group_id: Mapped[int] = mapped_column(
        ForeignKey("academic_groups.id", ondelete="CASCADE")
    )
    student_id: Mapped[int] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), index=True
    )
