from django.db import models


class User(models.Model):
    username = models.CharField(max_length=100, unique=True)
    full_name = models.CharField(max_length=150)
    password_hash = models.CharField(max_length=255)
    role = models.CharField(max_length=11)
    faculty_employee_id = models.CharField(max_length=50, null=True, blank=True)
    student_enrollment_number = models.CharField(max_length=50, null=True, blank=True)
    school_id = models.IntegerField(null=True, blank=True)
    is_active = models.BooleanField()
    last_login_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField()
    updated_at = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "users"
        ordering = ["username"]

    def __str__(self) -> str:
        return self.username
