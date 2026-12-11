# Timetable Solver Constraints

Snapshot of what the CP-SAT solver actually enforces today, to use as a reference
in future sessions. Solver stack: Google OR-Tools CP-SAT.

Core files:
- `app/optimisation/model_context.py` — model construction (exactly-one, busy/overlap vars)
- `app/optimisation/constraints.py` — hard/flexible/soft constraint builders + wiring
- `app/optimisation/objectives.py` — reusable penalty helpers (gap, excess, spreading)
- `app/optimisation/solver.py` — build_model/solve, objective = weighted sum of soft terms
- `app/optimisation/penalties.py` — independent post-solve recomputation (reporting/verification)
- `app/domain/candidates.py`, `room_candidates.py`, `room_suitability.py`, `room_placement.py`,
  `scheduling_candidate_domains.py` — candidate-generation-time hard filters (infeasible
  options are simply never generated, so these never show up as CP-SAT constraints)
- `app/domain/hard_constraints.py`, `domain/conflicts.py`, `domain/validator.py`,
  `domain/diagnostics.py` — conflict definitions used by the pre/post-solve validator
- `app/core/timetable_config.py` — Pydantic/TOML schema for every configurable constraint

Note: `app/optimisation/theory_sessions.py`, `subject_spreading.py`,
`student_free_periods.py`, `faculty_time_preferences_objective.py`, and
`build_faculty_workload_objective()` in `faculty_workload.py` are **dead code** — not
imported by the active solver path. They look like earlier implementations superseded
by the builders in `constraints.py`. Only `calculate_s2_penalty` from
`faculty_workload.py` is used, and only for post-solve reporting.

## 1. Hard constraints (implemented)

### Always-on, baked into model structure
- Each session scheduled exactly once — `model_context.py:218`
- No faculty double-booking — `model_context.py:245-247, 280-281`
- No student/academic-group double-booking. The solver checks the group hierarchy and
  explicit student memberships, including memberships inherited from batches
  (`model_context.py`). The independent validator checks both as well.
- No room double-booking — `model_context.py:251-253`
- Session fits within the day (valid start/duration) — `domain/candidates.py:59-62`
- Room type suitability (`required_room_type`) — `domain/room_suitability.py:17-19`
- Rooms must be owned by the course school, shared, or actively allocated to it.
- Room capacity ≥ academic-group size — `domain/room_suitability.py:21-30`
- Online/in-person mode rules (ONLINE never gets a room; EITHER gets both options) —
  `domain/room_suitability.py:14-15`, `domain/scheduling_candidate_domains.py:84-101`
- Global blocked slots — `domain/candidates.py:70-78`
- Faculty availability windows — `domain/candidates.py:119-134`
- Room availability windows — `domain/room_placement.py:8-22`,
  `scheduling_candidate_domains.py:106-110`, `room_candidates.py:45-57`

### Configurable hard constraints (candidate-generation filters, toggle in config)
- Group blocked slots — `domain/candidates.py:80-97` (`config.hard.group_blocked_slots.enabled`)
- Session locks (day/period/room pinned) — `domain/candidates.py:106-117`
  (`config.hard.locked_sessions.enabled`)
- Lunch-break crossing forbidden, when `no_session_across_lunch.mode == HARD` —
  `domain/candidates.py:99-104` (default mode is SOFT, weight 60)
- Role restrictions (which subject types a faculty designation may teach) — schema only
  (`timetable_config.py:260-277`, disabled by default); **not enforced in the solver or as
  a candidate filter** — only via pre-solve (`diagnostics.py:406-439`) and post-solve
  (`validator.py:279-289`) validation, which blocks the run if an existing assignment
  violates it. Does not steer the solver away from violations during solving.

### Optional hard constraints as real `model.add(...)` CP-SAT constraints
- `faculty_daily_span` (max minutes first-to-last period/day/faculty) — `constraints.py:59-90`,
  enabled by default, `max_minutes=480`
- `faculty_weekly_cap` (max weekly teaching hours/designation) — `constraints.py:100-110`,
  enabled by default
- `faculty_weekly_minimum` (min weekly teaching hours/designation) — `constraints.py:113-127`,
  disabled by default
- Any flexible constraint switched to `mode="hard"` also becomes a real constraint:
  `faculty_max_consecutive`, `student_max_consecutive` (`constraints.py:175-176`),
  `max_subject_sessions_per_day` (`constraints.py:242-243`) — all default to SOFT/OFF

## 2. Soft constraints / objective terms (implemented)

Summed into the objective at `solver.py:131-134` as `sum(weight * var)`, minimized.

Flexible (mode soft/hard/off + weight):
| Constraint | File:line | Default |
|---|---|---|
| `no_session_across_lunch` | constraints.py:135-144 | SOFT, weight 60 |
| `faculty_max_consecutive` | constraints.py:194-202 | SOFT, weight 40 |
| `student_max_consecutive` | constraints.py:205-213 | OFF, weight 30 |
| `max_subject_sessions_per_day` | constraints.py:216-259 | SOFT, weight 50 |

Soft (enabled + weight), legacy "S-number" labels noted where applicable:
| Constraint | File:line | Weight | Notes |
|---|---|---|---|
| `student_gaps` (S1) | constraints.py:267-276 | 100 | idle periods in student day |
| `student_min_free_periods` (S14) | constraints.py:279-300 | 90 | shortfall below `min_free`=2 |
| `subject_spreading` (S4) | constraints.py:303-322 | 80 | extra same-subject/day beyond first |
| `faculty_workload_balance` (S2) | penalties.py:161-170 | 70 | **reported only, excluded from objective** (constraints.py:841-847) — faculty hours fixed by assignment, not solver-controllable |
| `faculty_max_lectures_per_day` (S11) | constraints.py:325-356 | 60 | LECTURE sessions beyond `max_lectures`=2/day |
| `faculty_time_preference` (S3) | constraints.py:359-379 | 50 | outside MORNING/AFTERNOON/EVENING pref |
| `avoid_periods` | constraints.py:382-404 | 40 | configurable per period/subject-type/day |
| `faculty_gaps` | constraints.py:407-414 | 75 | idle periods in faculty day |
| `room_stability` | constraints.py:417-454 | 30 | distinct rooms/group/day beyond first |
| `subject_day_spacing` | constraints.py:457-485 | 35 | same subject on adjacent calendar days |
| `group_daily_load_balance` | constraints.py:488-511 | 30 | max-min day load per population |
| `parallel_batch_labs` | constraints.py:514-567 | 25 | sibling batches not in sync |
| `room_size_fit` | constraints.py:570-587 | 10 | wasted capacity beyond `waste_unit`=10 |
| `faculty_compact_days` | constraints.py:590-592 | 15 | disabled by default |
| `consistent_subject_time` | constraints.py:595-630 | 10 | disabled by default |
| `faculty_daily_load` | constraints.py:633-655 | 30 | periods beyond `max_periods`=4/day |
| `online_at_day_edges` | constraints.py:658-730 | 20 | ONLINE sandwiched between in-person |
| `faculty_preferred_day_off` | constraints.py:733-746 | 40 | disabled by default |
| `stability_vs_previous` | constraints.py:749-775 | 50 | disabled by default; vs. previous snapshot |

## 3. Config present but not wired into the solver

- `role_restrictions` (`timetable_config.py:260-277`) — validation-only, see above.
- Dead-code duplicate modules (not on the active path, worth deleting or reconciling):
  `theory_sessions.py`, `subject_spreading.py`, `student_free_periods.py`,
  `faculty_time_preferences_objective.py`, `build_faculty_workload_objective()` in
  `faculty_workload.py`.

## 4. Known gaps — not implemented at all

- Minimum gap between sessions of the same course beyond adjacent-day spacing
- Max sessions per week per subject (only per-day caps exist)
- Faculty back-to-back sessions in distant rooms (no travel-time constraint)
- Equipment/feature-based room matching beyond type + capacity (e.g. projector, lab gear)
- Automatic splitting and merging of student groups
- Per-faculty max number of distinct subjects/courses
- Max consecutive days of the same subject across the week
- Preferred room per faculty/subject (room stability only tracks student groups)

## 5. Joint classes and fixed placements

Use a joint group for a class delivered once to multiple groups from the same school.
Create a standalone academic group with a code and a descriptive name. Assign the shared
class once to that group. Keep separate tutorials and labs assigned to their own groups
or batches. Record student enrollments on the participating groups.

Add the participating group codes to the timetable TOML.

```toml
[[joint_groups]]
group = "ENV-BTECH-BSC"
members = ["BTECH-G2", "BSC-Y1"]
```

The joint class reserves one room and one faculty member. The room must seat the
combined attendance. The solver reserves time for every participating group and
respects their blocked periods, including those of their batches.

Use existing session locks to keep selected sessions on their manual day and period,
with an optional room. Unlocked sessions can be placed by the solver in the same run.

---
*Originally generated 2026-12-01 by reading the working tree directly
(`app/optimisation/` and `app/domain/`). Re-verify line numbers if the code has moved on.*
