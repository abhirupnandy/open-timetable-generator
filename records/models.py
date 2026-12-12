"""Unmanaged Django mappings for tables owned by the current Alembic schema.

These models deliberately use ``managed = False`` during the parallel port:
Alembic remains the schema owner until the Django migration has been verified
against a production database copy.
"""

from django.db import models


class School(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150, unique=True)
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "schools"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class Faculty(models.Model):
    class Designation(models.TextChoices):
        ASSISTANT_PROFESSOR = "ASSISTANT_PROFESSOR", "Assistant professor"
        ASSOCIATE_PROFESSOR = "ASSOCIATE_PROFESSOR", "Associate professor"
        PROFESSOR = "PROFESSOR", "Professor"
        PHD_SCHOLAR = "PHD_SCHOLAR", "PhD scholar"

    class TimePreference(models.TextChoices):
        ANY = "ANY", "Any"
        MORNING = "MORNING", "Morning"
        AFTERNOON = "AFTERNOON", "Afternoon"
        EVENING = "EVENING", "Evening"

    employee_id = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=150)
    email = models.EmailField(max_length=255, unique=True)
    designation = models.CharField(max_length=32, choices=Designation.choices)
    time_preference = models.CharField(
        max_length=16,
        choices=TimePreference.choices,
        default=TimePreference.ANY,
    )
    preferred_day_off = models.CharField(max_length=9, null=True, blank=True)
    allowed_days = models.JSONField(null=True, blank=True)
    school = models.ForeignKey(School, on_delete=models.DO_NOTHING, db_column="school_id")
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "faculty"
        ordering = ["employee_id"]

    def __str__(self) -> str:
        return f"{self.employee_id} — {self.name}"


class Course(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    school = models.ForeignKey(School, on_delete=models.DO_NOTHING, db_column="school_id")
    duration_years = models.IntegerField()
    total_semesters = models.IntegerField()
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "courses"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class Room(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    room_type = models.CharField(max_length=20)
    capacity = models.IntegerField()
    school = models.ForeignKey(
        School, on_delete=models.DO_NOTHING, db_column="school_id", null=True, blank=True
    )
    is_shared = models.BooleanField()
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "rooms"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class RoomAllocation(models.Model):
    room = models.ForeignKey(Room, on_delete=models.DO_NOTHING, db_column="room_id")
    school = models.ForeignKey(School, on_delete=models.DO_NOTHING, db_column="school_id")
    allocated_by_user_id = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "room_allocations"
        ordering = ["school_id", "room_id"]


class Subject(models.Model):
    code = models.CharField(max_length=30, unique=True)
    name = models.CharField(max_length=150)
    subject_type = models.CharField(max_length=20)
    school = models.ForeignKey(
        School, on_delete=models.DO_NOTHING, db_column="school_id", null=True, blank=True
    )
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "subjects"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class Student(models.Model):
    enrollment_number = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=150, null=True, blank=True)
    email = models.EmailField(max_length=254, null=True, blank=True)

    class Meta:
        managed = False
        db_table = "students"

    def __str__(self) -> str:
        return self.enrollment_number


class AcademicGroup(models.Model):
    code = models.CharField(max_length=50, unique=True)
    name = models.CharField(max_length=150)
    group_type = models.CharField(max_length=10)
    students = models.ManyToManyField(
        Student, through="StudentGroupMembership", related_name="groups"
    )
    course = models.ForeignKey(Course, on_delete=models.DO_NOTHING, db_column="course_id")
    parent_group = models.ForeignKey(
        "self",
        on_delete=models.DO_NOTHING,
        db_column="parent_group_id",
        null=True,
        blank=True,
        related_name="child_groups",
    )
    capacity = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "academic_groups"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.code} — {self.name}"


class StudentGroupMembership(models.Model):
    academic_group = models.ForeignKey(AcademicGroup, on_delete=models.DO_NOTHING)
    student = models.ForeignKey(Student, on_delete=models.DO_NOTHING)

    class Meta:
        managed = False
        db_table = "student_group_memberships"
        constraints = [
            models.UniqueConstraint(
                fields=["academic_group", "student"], name="uq_student_group_membership"
            )
        ]


class TeachingAssignment(models.Model):
    subject = models.ForeignKey(Subject, on_delete=models.DO_NOTHING, db_column="subject_id")
    course = models.ForeignKey(Course, on_delete=models.DO_NOTHING, db_column="course_id")
    academic_group = models.ForeignKey(
        AcademicGroup, on_delete=models.DO_NOTHING, db_column="academic_group_id"
    )
    faculty = models.ForeignKey(Faculty, on_delete=models.DO_NOTHING, db_column="faculty_id")
    sessions_per_week = models.IntegerField()
    duration_periods = models.IntegerField()
    mode = models.CharField(max_length=10)
    required_room_type = models.CharField(max_length=50, null=True, blank=True)
    allow_across_lunch = models.BooleanField(null=True, blank=True)
    is_active = models.BooleanField()
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "teaching_assignments"
        ordering = ["id"]


class Unavailability(models.Model):
    resource_type = models.CharField(max_length=7)
    resource_id = models.IntegerField()
    day = models.CharField(max_length=9)
    start_period = models.IntegerField()
    end_period = models.IntegerField()
    reason = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "unavailability"
        ordering = ["resource_type", "resource_id", "day", "start_period"]


class GroupBlockedSlot(models.Model):
    academic_group = models.ForeignKey(
        AcademicGroup, on_delete=models.DO_NOTHING, db_column="academic_group_id"
    )
    day = models.CharField(max_length=9)
    period = models.IntegerField()
    label = models.CharField(max_length=100, null=True, blank=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "group_blocked_slots"
        ordering = ["academic_group_id", "day", "period"]


class SessionLock(models.Model):
    teaching_assignment = models.ForeignKey(
        TeachingAssignment, on_delete=models.DO_NOTHING, db_column="teaching_assignment_id"
    )
    session_number = models.IntegerField()
    day = models.CharField(max_length=9)
    start_period = models.IntegerField()
    room_id = models.IntegerField(null=True, blank=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "session_locks"
        ordering = ["teaching_assignment_id", "session_number"]
