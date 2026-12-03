# Django + HTMX Port Plan

## Objective

Port the Open Timetable Generator from FastAPI + SQLAlchemy + React to Django + Django templates + HTMX while preserving the existing user experience, workflows, data formats, permissions, solver behavior, exports, and operational expectations.

The port should change the internals substantially without forcing users to relearn the product. Existing concepts such as schools, courses, faculty, rooms, subjects, groups, assignments, constraints, timetable runs, exports, and roles must remain recognizable.

The OR-Tools scheduling engine, domain model, diagnostics, validators, penalty calculators, and export behavior should be retained where possible. Only the application, persistence, authentication, presentation, and integration layers should be replaced.

## Non-negotiable compatibility goals

- Preserve the main navigation and page concepts: Overview, Import Data, Edit Data, Constraints, Generate, Runs, and Timetable.
- Preserve workbook sheets, column names, codes, validation behavior, and import/export semantics.
- Preserve role behavior for ADMIN, COORDINATOR, and FACULTY users.
- Preserve timetable run statuses, progress stages, logs, failure details, cancellation, publishing, and result downloads.
- Preserve CSV, Excel, PDF, score-report, configuration-snapshot, and input-snapshot outputs.
- Preserve the solver's hard constraints, flexible constraints, soft penalties, diagnostics, and independent validation.
- Preserve deep links wherever practical; add redirects for any unavoidable URL changes.
- Preserve the existing database contents through a controlled migration rather than asking users to re-enter data.
- Preserve deployment through one application server serving the UI and backend.

## Target architecture

```text
Browser
  ├── Django HTML pages
  ├── HTMX partial requests
  └── Small custom JavaScript for grid interactions
        ↓
Django project
  ├── URL routing
  ├── views and forms
  ├── templates and template fragments
  ├── authentication and permissions
  ├── run orchestration
  └── Django ORM
        ↓
Existing domain and solver packages
  ├── app/domain
  ├── app/optimisation
  ├── app/data_io
  └── app/export
        ↓
SQLite/PostgreSQL + worker processes
```

The target should use PostgreSQL in production, while retaining SQLite support for local development and tests.

## Phase 0: Baseline and compatibility inventory

- [ ] Freeze the current application behavior in a compatibility checklist.
- [ ] Record every existing API route, HTTP method, status code, request shape, response shape, permission rule, and error format.
- [ ] Record every frontend route and the user-visible states for loading, empty, success, validation failure, authorization failure, and server failure.
- [ ] Record all workbook sheets, columns, enums, validation rules, example rows, and import error messages.
- [ ] Record all timetable run stages, statuses, cancellation behavior, generated filenames, and download URLs.
- [ ] Record current database tables, columns, indexes, constraints, foreign keys, and migration history.
- [ ] Capture screenshots or browser snapshots of the existing major pages for visual comparison.
- [ ] Run and preserve the existing backend and frontend test suites as the baseline.
- [ ] Add a small seeded end-to-end fixture that imports sample data, solves it, validates it, and exports all artifacts.

## Phase 1: Create the Django application shell

- [ ] Add Django and compatible production dependencies.
- [ ] Create a Django project package, for example `django_project/`.
- [ ] Create focused Django apps:
  - `accounts` for users, roles, sessions, and password workflows.
  - `timetable` for domain-facing pages, runs, timetable views, and publishing.
  - `records` for schools, courses, faculty, rooms, subjects, groups, and assignments.
  - `constraints` for configuration editing and constraint presentation.
  - `data_io_web` for upload/download views around the existing workbook services.
  - `exports_web` for protected export and PDF download views.
- [ ] Add environment-based settings for secret key, database URL, output directory, timetable configuration path, session lifetime, secure cookies, logging, and worker behavior.
- [ ] Add Django URL routing with an `/api/` compatibility namespace and HTML page routes.
- [ ] Add a health endpoint at `/health` with the same response and status behavior as today.
- [ ] Add static and media/output configuration without exposing arbitrary filesystem paths.
- [ ] Add production security settings: CSRF protection, secure session cookies, allowed hosts, trusted origins, HSTS configuration, and secure headers.

## Phase 2: Replace SQLAlchemy models with Django models

Implement Django models for the existing entities:

- [ ] School
- [ ] Course
- [ ] Faculty
- [ ] Room
- [ ] Subject
- [ ] AcademicGroup
- [ ] TeachingAssignment
- [ ] Unavailability
- [ ] GroupBlockedSlot
- [ ] SessionLock
- [ ] TimetableRun
- [ ] User/profile linkage where needed

For each model:

- [ ] Preserve stable business codes and employee IDs.
- [ ] Preserve uniqueness rules and nullable behavior.
- [ ] Preserve enum values exactly, including serialized values used in workbooks and configuration.
- [ ] Preserve active/deleted semantics.
- [ ] Add explicit indexes for common lookups and run polling.
- [ ] Add database-level constraints where supported.
- [ ] Add `created_at` and `updated_at` behavior consistently.
- [ ] Add readable `__str__` methods for the Django admin and logs.

Do not immediately delete the SQLAlchemy models. Keep them available during the transition if they are still needed by the old application or migration scripts.

## Phase 3: Database migration and data preservation

- [ ] Decide whether to reuse the current table names or migrate to Django-style table names. Reusing table names is preferred to reduce data movement.
- [ ] Configure Django model `db_table` values where necessary.
- [ ] Create initial Django migrations that accurately describe the current schema.
- [ ] Write a migration verification command that compares table names, columns, indexes, foreign keys, row counts, and representative records before and after the port.
- [ ] Back up the production database before any migration.
- [ ] Run the Django migration against a copy of the real database first.
- [ ] Verify all foreign-key relationships, group hierarchies, faculty account links, locks, availability entries, and timetable run metadata.
- [ ] Preserve existing output files and associate them with the correct `TimetableRun` records.
- [ ] Provide a rollback procedure that restores the database and points the old application at the previous version.

## Phase 4: Port authentication and authorization

- [ ] Replace the custom HMAC session implementation with Django authentication and signed sessions.
- [ ] Preserve usernames, password reset behavior, session expiry, logout, and password-change invalidation.
- [ ] Map existing roles to Django groups or permissions:
  - ADMIN: full access, including users.
  - COORDINATOR: data, constraints, runs, and exports.
  - FACULTY: read-only access to succeeded runs filtered to their own sessions and PDF output.
- [ ] Preserve faculty linkage by employee ID rather than database ID.
- [ ] Implement equivalent first-admin setup behavior.
- [ ] Implement equivalent management commands for user creation, listing, and password reset.
- [ ] Add permission tests for every page, HTMX endpoint, compatibility API endpoint, and download.
- [ ] Ensure HTMX requests receive appropriate login redirects or `HX-Redirect` responses.

## Phase 5: Adapt the domain and solver boundary

The solver should not be rewritten as part of the web port.

- [ ] Keep `app/domain` independent of Django and HTTP concerns.
- [ ] Keep `app/optimisation` independent of Django and template concerns.
- [ ] Replace `app/domain/db_input.py` database adapters with Django-queryset adapters.
- [ ] Replace database render-data loaders with Django-backed adapters.
- [ ] Keep `SchedulingProblem`, `TimetableInput`, `Timetable`, candidate domains, diagnostics, validator, and score-report interfaces stable.
- [ ] Add a repository/service layer so views do not construct solver inputs directly.
- [ ] Make all solver-facing queries explicit and optimized with `select_related`/`prefetch_related`.
- [ ] Add contract tests proving that Django-loaded input produces the same solver input as the current SQLAlchemy implementation.
- [ ] Preserve configuration loading from `config/timetable.toml` and its validation behavior.

## Phase 6: Port data import and export workflows

- [ ] Keep `app/data_io/spec.py` as the single workbook schema definition.
- [ ] Keep the existing workbook template, blank template, sample workbook, importer, exporter, and validation messages.
- [ ] Replace SQLAlchemy write operations in `_replace_all` with a Django transaction using `transaction.atomic()`.
- [ ] Ensure imports validate the complete workbook before modifying any data.
- [ ] Add protected Django download views for blank template, example workbook, and current data.
- [ ] Add an HTMX upload form that returns row-level validation errors without replacing the whole page.
- [ ] Preserve export filenames and content.
- [ ] Add tests comparing pre-port and post-port workbook outputs for the same database fixture.

## Phase 7: Rebuild CRUD pages with Django templates and HTMX

For each resource, provide list, filter, sort, create, edit, delete, and validation behavior:

- [ ] Schools
- [ ] Courses
- [ ] Faculty
- [ ] Rooms
- [ ] Subjects
- [ ] Groups, including parent/batch relationships
- [ ] Teaching assignments
- [ ] Unavailability
- [ ] Group blocked slots
- [ ] Session locks

Use a consistent pattern:

- Full-page GET renders the page shell.
- HTMX GET renders table/filter/modal fragments.
- HTMX POST renders the updated row or form with validation errors.
- Successful mutations return an `HX-Trigger` event for toast/count refreshes.
- Delete operations require confirmation and return the updated table fragment.
- Server-side permissions are checked on every request.

Avoid exposing raw model forms where business validation is more complex. Use explicit forms and service functions for imports, locks, assignments, and hierarchy changes.

## Phase 8: Port the constraints page

- [ ] Keep the Pydantic timetable configuration model as the validation source initially.
- [ ] Add Django forms generated from or coordinated with the existing configuration schema.
- [ ] Render calendar, solver, hard, flexible, and soft constraint sections as server-side form fragments.
- [ ] Add HTMX field-level validation where useful.
- [ ] Preserve unknown-key rejection, invalid-period rejection, negative-weight rejection, and reset-to-default behavior.
- [ ] Save configuration atomically.
- [ ] Display a configuration version and last-updated timestamp.
- [ ] Preserve configuration snapshots in every run.
- [ ] Add tests proving that the same invalid configurations are rejected before and after the port.

## Phase 9: Port run orchestration

- [ ] Keep one run record per solve attempt.
- [ ] Keep the separate worker-process design so solving remains cancellable and safe with multiple web workers.
- [ ] Replace FastAPI `RunManager` integration with a Django service/manager.
- [ ] Use a durable database state machine for queued, running, succeeded, failed, cancelled, and published states.
- [ ] Store stage, progress log, error summary, error detail, solver status, metrics, result payload, and output filenames.
- [ ] Preserve stale-run recovery after server restart.
- [ ] Prevent multiple active runs using both application locking and a database-safe check.
- [ ] Add protected start, cancel, retry, publish, edit, and delete actions.
- [ ] Add HTMX polling for run status and log fragments.
- [ ] Return `HX-Trigger` events when a run completes so the UI refreshes metrics and download links.
- [ ] Preserve existing run URLs and add redirects from any changed paths.

## Phase 10: Rebuild timetable views

- [ ] Recreate group, faculty, and room timetable grids as Django templates.
- [ ] Preserve parent-group and batch-session rendering rules.
- [ ] Preserve lunch, blocked slots, room labels, faculty labels, merged multi-period sessions, and print-friendly layouts.
- [ ] Add server-side filtering by run, group, faculty, room, and day.
- [ ] Add protected PDF and workbook download actions.
- [ ] Keep the existing layout/export modules where possible.

For interactive editing:

- [ ] Use small custom JavaScript for drag-and-drop, keyboard navigation, visual selection, and client-side highlighting.
- [ ] Send proposed changes to Django using `fetch()` or HTMX requests.
- [ ] Validate all edits on the server using the domain conflict and validator services.
- [ ] Return updated grid fragments or structured error fragments.
- [ ] Never treat browser-side conflict checks as authoritative.

## Phase 11: Rebuild the UI without user-visible workflow changes

- [ ] Create a shared base template with the existing navigation and role-aware menu items.
- [ ] Recreate the Overview page and setup checklist.
- [ ] Recreate Import Data.
- [ ] Recreate all Edit Data pages.
- [ ] Recreate Constraints.
- [ ] Recreate Generate.
- [ ] Recreate Run History.
- [ ] Recreate Timetable.
- [ ] Recreate Users for administrators.
- [ ] Preserve terminology, labels, success messages, failure messages, and download names.
- [ ] Use progressive enhancement: pages should remain understandable without JavaScript, while HTMX improves responsiveness.
- [ ] Add a small JavaScript layer only for interactions HTMX/templates cannot provide cleanly.
- [ ] Reuse existing CSS where practical, then remove React-specific styles after parity is achieved.

## Phase 12: Compatibility API

To avoid affecting existing users or integrations:

- [ ] Retain `/api/v1` routes during the transition.
- [ ] Implement compatibility views using Django JSON responses or Django REST Framework only if the API surface is large enough to justify it.
- [ ] Preserve authentication behavior for API clients, including Bearer tokens if currently used.
- [ ] Preserve response fields, error status codes, and pagination behavior.
- [ ] Add API contract tests that compare old and new responses for the same fixtures.
- [ ] Deprecate API routes only after usage has been measured and migration guidance exists.

## Phase 13: Background execution and deployment

- [ ] Keep the solver worker as a separate process initially.
- [ ] Define a stable worker command and environment contract.
- [ ] Ensure worker logs are attached to the correct run.
- [ ] Add graceful shutdown handling for web and worker processes.
- [ ] Decide whether to introduce Celery/RQ only if run volume requires a queue. Do not add a queue solely as part of the framework migration.
- [ ] Update deployment scripts, service definitions, health checks, static collection, migration commands, and backup procedures.
- [ ] Test with SQLite locally and PostgreSQL in a staging environment.

## Phase 14: Testing strategy

### Unit tests

- [ ] Django model constraints and service functions.
- [ ] Forms and validation messages.
- [ ] Permission checks.
- [ ] Workbook import/export adapters.
- [ ] Django-to-domain input conversion.
- [ ] Run state transitions.

### Contract tests

- [ ] Existing API responses versus compatibility API responses.
- [ ] Existing workbook outputs versus new workbook outputs.
- [ ] Existing solver inputs versus Django-generated solver inputs.
- [ ] Existing score reports versus new score reports.

### Integration tests

- [ ] First-admin setup and login.
- [ ] Import sample workbook.
- [ ] Edit records through HTML and HTMX requests.
- [ ] Update constraints.
- [ ] Start, poll, cancel, and complete a run.
- [ ] View and download results.
- [ ] Verify role-specific access.
- [ ] Recover interrupted runs.

### Browser tests

- [ ] Use Playwright or Selenium for the critical user journeys.
- [ ] Test progressive enhancement for core forms.
- [ ] Test HTMX partial updates, modals, toasts, polling, and redirects.
- [ ] Test timetable grid interactions if editing is enabled.

### Performance tests

- [ ] Import the realistic sample workbook.
- [ ] Load large resource lists with pagination.
- [ ] Poll active runs under multiple concurrent users.
- [ ] Render large timetable grids.
- [ ] Solve with the existing worker and compare performance/memory with the current application.

## Phase 15: Cutover plan

Use a parallel-run migration rather than a big-bang replacement.

1. Build Django against a copy of the current database.
2. Run model, import, solver-input, export, and permission contract tests.
3. Deploy Django in staging with the same configuration and sample/production-like data.
4. Run old and new applications against equivalent database snapshots.
5. Compare page workflows, API responses, solver results, score reports, and exports.
6. Enable read-only pilot access for selected coordinators.
7. Enable data editing and run generation after pilot sign-off.
8. Keep the old FastAPI/React application available behind a rollback route or deployment slot.
9. Take a final database backup and maintenance window.
10. Switch the main URL to Django.
11. Monitor errors, run failures, response times, worker health, and downloads.
12. Remove the old application only after the rollback window expires.

## Definition of done

- [ ] All existing user workflows are available in Django/HTMX.
- [ ] Existing users can log in with their existing accounts or receive a documented seamless account migration.
- [ ] Existing data is preserved and verified.
- [ ] Existing workbooks import and export successfully.
- [ ] Existing timetable runs remain inspectable.
- [ ] New runs produce equivalent or intentionally improved solver results.
- [ ] All roles retain equivalent permissions.
- [ ] All critical URLs either remain unchanged or redirect correctly.
- [ ] CSV, Excel, PDF, score report, and snapshots remain available.
- [ ] Backend, frontend/browser, migration, compatibility, and performance tests pass.
- [ ] Rollback has been rehearsed successfully.
- [ ] Documentation and deployment instructions are updated.

## Recommended implementation order

1. Baseline tests and compatibility inventory.
2. Django shell and settings.
3. Django models and database compatibility.
4. Authentication and permissions.
5. Django-to-domain adapters.
6. Workbook import/export integration.
7. CRUD pages with HTMX.
8. Constraints page.
9. Run orchestration and polling.
10. Timetable views and exports.
11. Compatibility API.
12. Browser tests and visual parity.
13. Staging parallel run.
14. Production cutover and rollback validation.

## Key design decision

The safest port is not a rewrite of the scheduling engine. Django/HTMX should replace the web and persistence layers while the domain, CP-SAT optimisation, diagnostics, validation, score reporting, data specification, and export logic remain reusable. This provides the requested internal change while minimizing behavioral changes for users.
