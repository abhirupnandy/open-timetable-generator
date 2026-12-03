"""Framework-neutral entrypoint for one isolated timetable worker run."""

from __future__ import annotations

import threading
from pathlib import Path

from app.core.timetable_config import TimetableConfig


def execute_run(
    run_id: str,
    config: TimetableConfig,
    cancel_event: threading.Event,
) -> None:
    """Compatibility wrapper for the Django-native worker implementation."""

    from django.conf import settings
    from app.django_worker import execute_run as django_execute_run

    django_execute_run(run_id, config, cancel_event, settings.OUTPUT_DIR)
