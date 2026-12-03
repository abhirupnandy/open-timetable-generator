# TODO

## High priority

- [x] Make the complete backend pytest suite run reliably locally and in CI.
- [x] Add CI quality gates for Ruff, backend tests, frontend typechecking, frontend tests, frontend builds, migrations, and a sample-data solve.
- [ ] Remove or reconcile dead/legacy solver modules and document the active optimisation path.
- [ ] Enforce `role_restrictions` during candidate generation so invalid faculty/subject combinations are excluded before solving.
- [ ] Add candidate-domain and model-size safeguards, including warnings for estimated memory usage and excessive worker counts.
- [ ] Improve run concurrency, cancellation, stale-worker detection, and process cleanup.

## Backend and database

- [ ] Add database indexes for run status, assignment references, faculty employee IDs, group codes, and timestamps.
- [ ] Add pagination, sorting, and server-side filtering to CRUD list endpoints.
- [ ] Version timetable configurations and preserve validated configuration snapshots for reproducible runs.
- [ ] Add structured logging and metrics for candidate counts, model size, presolve time, solve time, memory usage, penalties, and failure categories.

## Solver capabilities

- [ ] Add faculty travel-time constraints for sessions in distant rooms.
- [ ] Add equipment and feature-based room suitability constraints.
- [ ] Add maximum weekly sessions per subject.
- [ ] Add preferred rooms for faculty and subjects.
- [ ] Add maximum consecutive teaching days.
- [ ] Add course-level session spacing constraints.

## Frontend

- [ ] Improve retry and backoff behavior for API requests and run polling.
- [ ] Make failed-run diagnostics more visible and actionable.
- [ ] Show a warning when frontend and backend API versions are incompatible.

