"""Standalone entrypoint that executes one timetable run outside the API process.

Invoked as ``python -m app.solver_worker <run_id> <config_json_path>`` by
``RunManager.start`` (see ``app.api.v1.timetable``). Running the solve in its
own OS process means it can be cancelled with a signal (``RunManager.cancel``)
regardless of which API worker handles the HTTP request, and a run survives
an API process restart instead of being silently orphaned.

``DATABASE_URL`` and ``OUTPUT_DIR`` are read from the environment (set by
``RunManager.start``) so this process talks to the same database and output
directory as the API that spawned it, including in tests with an isolated
per-test database.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading
from pathlib import Path

# Registered at import time, before the heavier imports in main() (FastAPI,
# SQLAlchemy, ortools) run, so a cancel sent while those are still loading
# sets the event instead of killing this process via the default SIGTERM
# action (which would leave the run's database row stuck as "running" with
# no process left to finish it).
cancel_event = threading.Event()
signal.signal(signal.SIGTERM, lambda *_args: cancel_event.set())


def main() -> None:
    run_id, config_path = sys.argv[1], sys.argv[2]

    from app.core.config import settings
    from app.core.logging import configure_logging
    from app.core.timetable_config import TimetableConfig
    from app.db.session import get_session_factory

    configure_logging(settings.output_dir, settings.log_level)

    # Imported lazily (after logging is configured, and after DATABASE_URL /
    # OUTPUT_DIR are read from the environment above) to avoid pulling in
    # FastAPI routing machinery before it's needed; RunManager is reused as-is
    # so the run pipeline (loading data, solving, validating, exporting)
    # isn't duplicated here.
    from app.api.v1.timetable import RunManager

    config = TimetableConfig.model_validate_json(Path(config_path).read_text())

    manager = RunManager(get_session_factory(), Path(settings.output_dir), recover=False)
    manager._execute(run_id, config, cancel_event=cancel_event)


if __name__ == "__main__":
    logging.getLogger("timetable.runs").info("solver worker starting: %s", sys.argv[1:])
    main()
