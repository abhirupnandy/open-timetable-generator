from django.contrib import admin

from .models import Faculty, School


@admin.register(School)
class SchoolAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "is_active")
    search_fields = ("code", "name")


@admin.register(Faculty)
class FacultyAdmin(admin.ModelAdmin):
    list_display = ("employee_id", "name", "designation", "school", "is_active")
    list_filter = ("designation", "is_active", "school")
    search_fields = ("employee_id", "name", "email")
