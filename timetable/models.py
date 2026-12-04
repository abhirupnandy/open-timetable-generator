from django.db import models


class TimetableRun(models.Model):
    id = models.CharField(max_length=12, primary_key=True)
    status = models.CharField(max_length=20)
    stage = models.CharField(max_length=40)
    started_at = models.DateTimeField()
    finished_at = models.DateTimeField(null=True, blank=True)
    max_time_seconds = models.FloatField()
    elapsed_seconds = models.FloatField()
    session_count = models.IntegerField()
    pid = models.IntegerField(null=True, blank=True)
    cancel_requested = models.BooleanField(default=False)
    solver_status = models.CharField(max_length=30, null=True, blank=True)
    total_weighted_penalty = models.IntegerField(null=True, blank=True)
    log = models.TextField(default="", blank=True)
    error_summary = models.TextField(null=True, blank=True)
    error_detail = models.TextField(null=True, blank=True)
    result_json = models.JSONField(null=True, blank=True)
    files_json = models.JSONField(default=list, blank=True)
    published = models.BooleanField(default=False)
    source_run_id = models.CharField(max_length=12, null=True, blank=True)
    is_edited = models.BooleanField(default=False)

    class Meta:
        managed = False
        db_table = "timetable_runs"
        constraints = [
            models.UniqueConstraint(
                fields=["status"], condition=models.Q(status="running"),
                name="uq_timetable_runs_running",
            ),
            models.UniqueConstraint(
                fields=["published"], condition=models.Q(published=True),
                name="uq_timetable_runs_published",
            ),
        ]
        ordering = ["-started_at"]

    def __str__(self) -> str:
        return f"{self.id} ({self.status})"
