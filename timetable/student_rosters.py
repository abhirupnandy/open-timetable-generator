"""Validate and apply a single group's student roster."""

from datetime import UTC, datetime

from django import forms
from django.db import IntegrityError, transaction

from app.data_io.importer import ImportIssue, ImportResult, parse_workbook, student_email
from app.data_io.spec import STUDENT_ROSTER
from records.models import AcademicGroup, Course, Student


class StudentRosterForm(forms.Form):
    workbook = forms.FileField()
    email_domain = forms.CharField(max_length=253)
    group_id = forms.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    course_id = forms.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    parent_group_id = forms.IntegerField(required=False, min_value=1, max_value=2**63 - 1)
    group_type = forms.ChoiceField(required=False, choices=[("GROUP", "Group"), ("BATCH", "Batch")])
    code = forms.CharField(required=False, max_length=50)
    name = forms.CharField(required=False, max_length=150)
    capacity = forms.IntegerField(required=False, min_value=1, max_value=2**31 - 1)
    replace = forms.BooleanField(required=False)

    def clean_email_domain(self):
        domain = self.cleaned_data["email_domain"]
        try:
            return student_email("student", f"student@{domain}").split("@", 1)[1]
        except ValueError as exc:
            raise forms.ValidationError("Enter an email domain such as university.edu.") from exc

    def clean(self):
        values = super().clean()
        if values.get("group_id") is None:
            for field in ("course_id", "group_type", "code", "name"):
                if not values.get(field) and field not in self.errors:
                    self.add_error(field, "Required when creating a group or batch.")
            if values.get("group_type") == "BATCH" and not values.get("parent_group_id"):
                self.add_error("parent_group_id", "Choose the group this batch belongs to.")
        return values


def import_student_roster(data: bytes, options: dict) -> ImportResult:
    sheet = STUDENT_ROSTER.name
    parsed, issues = parse_workbook(data, sheets=(STUDENT_ROSTER,))
    if issues:
        return ImportResult(ok=False, issues=issues)

    students = {}
    for row, item in parsed[sheet]:
        number = item["enrollment_number"]
        if number in students:
            issues.append(
                ImportIssue(sheet, row, "enrollment_number", "duplicate enrollment number")
            )
            continue
        try:
            email = student_email(number, f"{number}@{options['email_domain']}")
        except ValueError:
            issues.append(
                ImportIssue(
                    sheet,
                    row,
                    "enrollment_number",
                    "cannot be used before @ in an email address",
                )
            )
            continue
        students[number] = Student(enrollment_number=number, name=item["name"], email=email)
    if issues:
        return ImportResult(ok=False, issues=issues)
    if not students:
        return ImportResult(
            ok=False, issues=[ImportIssue(sheet, None, None, "add at least one student")]
        )

    created = 0
    try:
        with transaction.atomic():
            groups = AcademicGroup.objects.select_for_update()
            if options["group_id"] is not None:
                group = groups.filter(pk=options["group_id"], is_active=True).first()
                if group is None:
                    return _group_error("group_id", "Choose an active group or batch.")
            else:
                course = Course.objects.filter(pk=options["course_id"], is_active=True).first()
                if course is None:
                    return _group_error("course_id", "Choose an active course.")
                parent_id = options["parent_group_id"]
                if (
                    parent_id is not None
                    and not groups.filter(pk=parent_id, course=course, is_active=True).exists()
                ):
                    return _group_error(
                        "parent_group_id", "Choose an active parent in this course."
                    )
                group = AcademicGroup.objects.create(
                    code=options["code"],
                    name=options["name"],
                    group_type=options["group_type"],
                    course=course,
                    parent_group_id=parent_id,
                    capacity=options["capacity"],
                    is_active=True,
                    created_at=datetime.now(UTC),
                    updated_at=datetime.now(UTC),
                )
                created = 1

            Student.objects.bulk_create(
                (students[number] for number in sorted(students)),
                update_conflicts=True,
                unique_fields=["enrollment_number"],
                update_fields=["name", "email"],
            )
            saved = Student.objects.in_bulk(students, field_name="enrollment_number").values()
            if options["replace"]:
                group.students.set(saved)
            else:
                group.students.add(*saved)
    except IntegrityError:
        return _group_error(
            "code", "Could not save the roster. Check whether the group code exists."
        )

    return ImportResult(ok=True, counts={"Students": len(students), "Groups created": created})


def _group_error(field: str, message: str) -> ImportResult:
    return ImportResult(ok=False, issues=[ImportIssue("(group)", None, field, message)])
