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
    """Execute a run without exposing web routing to the process entrypoint.

    The execution implementation is still being extracted incrementally;
    keeping this seam stable lets Django and rollback workers share the same
    runtime.
    """

    from app.api.v1.timetable import RunManager
    from app.core.config import settings
    from app.db.session import get_session_factory

    manager = RunManager(get_session_factory(), Path(settings.output_dir), recover=False)
    manager._execute(run_id, config, cancel_event=cancel_event)
