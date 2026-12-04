from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field

from ortools.sat.python import cp_model

from app.core.timetable_config import TimetableConfig
from app.domain.diagnostics import Diagnostic, PreSolveError, run_presolve_checks
from app.domain.populations import GroupHierarchy
from app.domain.problem import SchedulingProblem
from app.domain.room_assignment import RoomAssignment
from app.domain.schedule import Timetable
from app.domain.scheduling_candidate import SchedulingCandidate
from app.domain.scheduling_candidate_domains import (
    EmptyDomainsError,
    build_scheduling_candidate_domains,
)
from app.optimisation.constraints import PenaltyTerm, apply_constraints
from app.optimisation.model_context import ModelContext, build_model_context

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PenaltyValue:
    key: str
    kind: str
    weight: int
    value: int

    @property
    def weighted(self) -> int:
        return self.weight * self.value


@dataclass(frozen=True)
class SolverResult:
    """Result returned by the CP-SAT solver."""

    timetable: Timetable
    status: str = "UNKNOWN"
    objective_value: float | None = None
    best_bound: float | None = None
    wall_time_seconds: float = 0.0
    build_time_seconds: float = 0.0
    penalties: tuple[PenaltyValue, ...] = ()
    diagnostics: tuple[Diagnostic, ...] = ()
    model_stats: dict[str, int] = field(default_factory=dict)

    def penalty(self, key: str) -> int | None:
        return next((item.value for item in self.penalties if item.key == key), None)


class InfeasibleTimetableError(RuntimeError):
    """CP-SAT proved the model infeasible or found no solution in time."""

    def __init__(
        self,
        status: str,
        diagnostics: list[Diagnostic],
        enabled_hard_constraints: list[str],
        solver_stats: dict[str, int | float] | None = None,
        response_stats: str | None = None,
        overlap_diagnostics: list[str] | None = None,
    ) -> None:
        self.status = status
        self.diagnostics = diagnostics
        self.enabled_hard_constraints = enabled_hard_constraints
        self.solver_stats = solver_stats or {}
        self.response_stats = response_stats or ""
        self.overlap_diagnostics = overlap_diagnostics or []

        lines = [f"CP-SAT could not find a timetable. Status={status}"]

        if diagnostics:
            lines.append("Pre-solve diagnostics:")
            lines.extend(f"  {item}" for item in diagnostics)
        else:
            lines.append("Pre-solve diagnostics found no obvious capacity problem.")

        lines.append("Enabled optional hard constraints (candidates to relax):")
        lines.extend(f"  - {name}" for name in enabled_hard_constraints or ["(none)"])
        if self.solver_stats:
            lines.append("CP-SAT model/search statistics:")
            lines.extend(f"  {key}: {value}" for key, value in self.solver_stats.items())
        if self.response_stats:
            lines.append("CP-SAT response diagnostics:")
            lines.extend(f"  {line}" for line in self.response_stats.splitlines() if line.strip())
        if self.overlap_diagnostics:
            lines.append("Mandatory overlap diagnostics:")
            lines.extend(f"  - {item}" for item in self.overlap_diagnostics)

        super().__init__("\n".join(lines))


class SolveCancelledError(RuntimeError):
    """The run was cancelled before CP-SAT found a feasible timetable."""

    def __init__(self, status: str) -> None:
        self.status = status
        super().__init__(f"Cancelled before a feasible timetable was found (status={status})")


@dataclass
class BuiltModel:
    context: ModelContext
    terms: list[PenaltyTerm]
    diagnostics: list[Diagnostic]

    @property
    def model(self) -> cp_model.CpModel:
        return self.context.model


def build_model(
    problem: SchedulingProblem,
    config: TimetableConfig | None = None,
) -> BuiltModel:
    """Run pre-solve checks and build the complete CP-SAT model."""

    config = config or TimetableConfig()
    timetable_input = problem.timetable_input

    hierarchy = GroupHierarchy(
        timetable_input.academic_group_parent_ids,
        (session.academic_group_id for session in timetable_input.sessions),
    )

    diagnostics = run_presolve_checks(timetable_input, config, hierarchy)
    errors = [item for item in diagnostics if item.severity == "error"]

    try:
        domains = build_scheduling_candidate_domains(problem, config, hierarchy=hierarchy)
    except EmptyDomainsError as exc:
        if errors:
            raise PreSolveError([*exc.diagnostics, *errors]) from exc
        raise

    if errors:
        raise PreSolveError(diagnostics)

    context = build_model_context(problem, domains, config, hierarchy)
    candidate_count = sum(len(items) for items in domains.values())
    estimated_model_mb = candidate_count * 0.004
    if candidate_count > 100_000:
        logger.warning(
            "Large timetable candidate domain: %d candidates across %d sessions "
            "(estimated model size %.1f MB)",
            candidate_count,
            len(domains),
            estimated_model_mb,
        )
    if config.solver.workers > 8:
        logger.warning(
            "Configured CP-SAT worker count %d is high; memory usage may be substantial",
            config.solver.workers,
        )
    terms = apply_constraints(context)

    objective_terms = [term.weight * term.var for term in terms if term.weight]

    if objective_terms:
        context.model.minimize(sum(objective_terms))

    _add_solution_hint(context)

    return BuiltModel(context=context, terms=terms, diagnostics=diagnostics)


def _add_solution_hint(context: ModelContext) -> None:
    """Warm-start from the previous timetable when one is supplied."""

    previous = context.timetable_input.previous_placements

    if not previous:
        return

    for session_id, candidates in context.domains.items():
        prior = previous.get(session_id)

        if prior is None:
            continue

        variables = context.candidate_vars[session_id]
        best: int | None = None

        for index, candidate in enumerate(candidates):
            placement = candidate.placement
            if placement.day != prior.day or placement.start_period != prior.start_period:
                continue
            room_id = candidate.room.id if candidate.room is not None else None
            if room_id == prior.room_id:
                best = index
                break
            if best is None:
                best = index

        if best is None:
            continue

        for index, variable in enumerate(variables):
            context.model.add_hint(variable, 1 if index == best else 0)


def _mandatory_overlap_diagnostics(context: ModelContext, config: TimetableConfig) -> list[str]:
    """Find overlap families whose relaxation allows a feasible placement.

    These checks are deliberately only run after CP-SAT proves the original
    model infeasible; they provide a useful explanation without changing the
    production model or its result.
    """
    findings: list[str] = []
    families = {
        "faculty": "faculty overlap",
        "group": "student-group overlap",
        "room": "room overlap",
    }
    for family, label in families.items():
        diagnostic_model = build_model_context(
            context.problem,
            context.domains,
            config,
            context.hierarchy,
            disabled_overlap=frozenset({family}),
        )
        apply_constraints(diagnostic_model)
        diagnostic_solver = cp_model.CpSolver()
        diagnostic_solver.parameters.max_time_in_seconds = 3.0
        diagnostic_solver.parameters.num_search_workers = 1
        status = diagnostic_solver.solve(diagnostic_model.model)
        if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            findings.append(
                f"Relaxing {label} constraints makes the model feasible; inspect {label} conflicts."
            )
        elif status == cp_model.UNKNOWN:
            findings.append(f"Could not complete the {label} relaxation check within 3 seconds.")
    return findings


# CP-SAT workers on this model use roughly 250MB each (observed: ~2GB for 8
# workers), which can exhaust a small server. ``_workers_within_memory`` caps
# the configured worker count to what's actually available.
_BYTES_PER_WORKER = 250 * 1024 * 1024


def _available_memory_bytes() -> int | None:
    try:
        pages = os.sysconf("SC_AVPHYS_PAGES")
        page_size = os.sysconf("SC_PAGE_SIZE")
    except (ValueError, AttributeError, OSError):
        return None
    if pages < 0 or page_size < 0:
        return None
    return pages * page_size


def _workers_within_memory(requested: int) -> int:
    available = _available_memory_bytes()
    if available is None:
        return requested
    by_memory = max(1, available // _BYTES_PER_WORKER)
    workers = max(1, min(requested, by_memory))
    if workers < requested:
        logger.warning(
            "Capping CP-SAT workers from %d to %d based on available memory",
            requested,
            workers,
        )
    return workers


def _watch_for_cancellation(
    solver: cp_model.CpSolver, cancel_event: threading.Event, stop: threading.Event
) -> None:
    """Call ``solver.stop_search()`` as soon as ``cancel_event`` is set.

    ``stop`` lets ``solve()`` retire this thread once solving has finished on
    its own, so a completed solve doesn't leave a thread polling forever.
    """

    while not stop.is_set():
        if cancel_event.wait(timeout=0.1):
            solver.stop_search()
            return


def solve(
    problem: SchedulingProblem,
    config: TimetableConfig | None = None,
    *,
    cancel_event: threading.Event | None = None,
) -> SolverResult:
    """Solve the timetable placement and room problem using CP-SAT.

    ``cancel_event``, when given, is polled from a background thread; setting
    it calls CP-SAT's ``stop_search()`` so a run can be cancelled from outside
    this call (e.g. an OS signal handler in the process running the solve).
    """

    config = config or TimetableConfig()

    build_start = time.perf_counter()
    built = build_model(problem, config)
    build_time = time.perf_counter() - build_start

    context = built.context

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = float(config.solver.max_time_seconds)
    solver.parameters.num_search_workers = _workers_within_memory(config.solver.workers)
    solver.parameters.log_search_progress = config.solver.log_progress

    if config.solver.random_seed is not None:
        solver.parameters.random_seed = config.solver.random_seed

    watcher = None
    watcher_stop = threading.Event()
    if cancel_event is not None:
        watcher = threading.Thread(
            target=_watch_for_cancellation,
            args=(solver, cancel_event, watcher_stop),
            daemon=True,
        )
        watcher.start()

    try:
        status = solver.solve(context.model)
    finally:
        watcher_stop.set()

    status_name = solver.status_name(status)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        if cancel_event is not None and cancel_event.is_set():
            raise SolveCancelledError(status_name)
        solver_stats = {
            "sessions": len(context.domains),
            "candidates": len(context.entries),
            "variables": len(context.model.proto.variables),
            "constraints": len(context.model.proto.constraints),
            "wall_time_seconds": round(solver.wall_time, 3),
            "branches": solver.num_branches,
            "conflicts": solver.num_conflicts,
            "booleans": solver.num_booleans,
        }
        response_stats = solver.response_stats()
        logger.warning("CP-SAT failed with %s\n%s", status_name, response_stats)
        overlap_diagnostics = _mandatory_overlap_diagnostics(context, config)
        raise InfeasibleTimetableError(
            status_name,
            built.diagnostics,
            config.enabled_optional_hard_constraints(),
            solver_stats,
            response_stats,
            overlap_diagnostics,
        )

    selected: list[SchedulingCandidate] = []

    for session_id, candidates in context.domains.items():
        variables = context.candidate_vars[session_id]
        selected_index = next(
            index for index, variable in enumerate(variables) if solver.value(variable) == 1
        )
        selected.append(candidates[selected_index])

    timetable = Timetable(
        placements=tuple(candidate.placement for candidate in selected),
        room_assignments=tuple(
            RoomAssignment(placement=candidate.placement, room=candidate.room)
            for candidate in selected
            if candidate.room is not None
        ),
    )

    penalties = tuple(
        PenaltyValue(term.key, term.kind, term.weight, int(solver.value(term.var)))
        for term in built.terms
    )

    proto = context.model.proto
    has_objective = bool(built.terms) and any(term.weight for term in built.terms)

    return SolverResult(
        timetable=timetable,
        status=status_name,
        objective_value=solver.objective_value if has_objective else None,
        best_bound=solver.best_objective_bound if has_objective else None,
        wall_time_seconds=solver.wall_time,
        build_time_seconds=build_time,
        penalties=penalties,
        diagnostics=tuple(built.diagnostics),
        model_stats={
            "sessions": len(context.domains),
            "candidates": len(context.entries),
            "variables": len(proto.variables),
            "constraints": len(proto.constraints),
        },
    )
