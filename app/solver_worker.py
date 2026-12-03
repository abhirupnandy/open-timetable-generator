"""Standalone entrypoint that executes one timetable run outside the API process.

Invoked as ``python -m app.solver_worker <run_id> <config_json_path>`` by the
run service. Running the solve in its own OS process means it can be cancelled
with a signal
regardless of which API worker handles the HTTP request, and a run survives
an API process restart instead of being silently orphaned.

``DATABASE_URL`` and ``OUTPUT_DIR`` are read from the environment (set by the
run service) so this process talks to the same database and output
directory as the API that spawned it, including in tests with an isolated
per-test database.
"""

from __future__ import annotations

import logging
import signal
import sys
import threading
from pathlib import Path

# Registered at import time, before the heavier imports in main() (Django,
# database adapters, ortools) run, so a cancel sent while those are still loading
# sets the event instead of killing this process via the default SIGTERM
# action (which would leave the run's database row stuck as "running" with
# no process left to finish it).
cancel_event = threading.Event()
signal.signal(signal.SIGTERM, lambda *_args: cancel_event.set())


def main() -> None:
    run_id, config_path = sys.argv[1], sys.argv[2]

    import os
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "django_project.settings")
    import django
    django.setup()

    from app.core.config import settings
    from app.core.logging import configure_logging
    from app.core.timetable_config import TimetableConfig
    from app.django_worker import execute_run

    configure_logging(settings.output_dir, settings.log_level)

    config = TimetableConfig.model_validate_json(Path(config_path).read_text())
    execute_run(run_id, config, cancel_event, settings.output_dir)


if __name__ == "__main__":
    logging.getLogger("timetable.runs").info("solver worker starting: %s", sys.argv[1:])
    main()
