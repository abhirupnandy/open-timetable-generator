"""Cancellation support: CP-SAT stops early when ``cancel_event`` is set."""

from __future__ import annotations

import threading

from app.optimisation.solver import _watch_for_cancellation, solve
from tests.optimisation import helpers as h
from tests.optimisation.test_solver_consistency import _random_problem


class _FakeSolver:
    def __init__(self) -> None:
        self.stopped = threading.Event()

    def stop_search(self) -> None:
        self.stopped.set()


def test_watcher_stops_the_solver_when_cancelled():
    """The watcher thread calls ``stop_search()`` once ``cancel_event`` fires."""

    solver = _FakeSolver()
    cancel_event = threading.Event()
    stop = threading.Event()

    watcher = threading.Thread(
        target=_watch_for_cancellation, args=(solver, cancel_event, stop), daemon=True
    )
    watcher.start()

    assert not solver.stopped.is_set()
    cancel_event.set()
    watcher.join(timeout=2)

    assert solver.stopped.is_set()
    assert not watcher.is_alive()


def test_watcher_exits_without_stopping_when_solve_finishes_first():
    """If solving finishes on its own, the watcher retires without acting."""

    solver = _FakeSolver()
    cancel_event = threading.Event()
    stop = threading.Event()

    watcher = threading.Thread(
        target=_watch_for_cancellation, args=(solver, cancel_event, stop), daemon=True
    )
    watcher.start()

    stop.set()
    watcher.join(timeout=2)

    assert not solver.stopped.is_set()
    assert not watcher.is_alive()


def test_no_cancel_event_solves_normally():
    problem = _random_problem(1)
    config = h.TimetableConfig.model_validate(h.base_config(max_time_seconds=5))

    result = solve(problem, config)
    assert result.status in ("OPTIMAL", "FEASIBLE")
