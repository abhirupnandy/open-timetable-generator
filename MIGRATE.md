# Migrate to Symfony with an on-demand Python solver

## Target runtime

Symfony in `front/` is the application users sign in to. It serves EasyAdmin and Twig pages, authorizes requests, and reads and writes the existing PostgreSQL database. Python starts for a timetable solve or solver-domain validation, returns structured results, and exits. Symfony serves accounts, records, settings, published timetables, and downloads while Python is idle and Django is stopped.

This is the implementation plan for the cutover. The current Symfony portal still calls the [Django API](django_project/urls.py) through [TimetableApi](front/src/Api/TimetableApi.php). Use the [current setup instructions](front/README.md) until the cutover checks pass.

| Component | Responsibility after cutover |
| --- | --- |
| Symfony and PostgreSQL | Accounts, authentication, school scoping, scheduling records, imports and seeding, settings, timetable history, publication, and scoped views and downloads |
| Symfony run service | Submit jobs, start and supervise the one-shot worker, record progress and errors, handle cancellation, and store solver results |
| Python and OR-Tools | Build solver input, solve, validate placements and manual edits, and calculate diagnostics and scores |
| Alembic | Apply schema changes to the existing PostgreSQL database during deployment |

## 1. Connect Symfony to the existing data

- Replace the in-memory Doctrine configuration in [the Symfony portal](front/config/packages/doctrine.yaml) with PostgreSQL. Map the existing tables with Doctrine DBAL or ORM. Keep Alembic as the schema owner and apply additions through the existing migrations. Verify both an empty install and an upgrade from the deployed schema.
- Move reads and writes behind Symfony services for accounts, school records, settings, and runs. Reuse the current controllers, forms, voters, and Twig pages. Replace their Django calls as each feature reaches parity.
- Replace Django token login and profile refresh with Symfony sessions and a PostgreSQL-backed account provider. Preserve user IDs, account states, roles, school IDs, faculty links, and student enrollment links. Verify Symfony against the [current scrypt hash format](app/core/security.py) with compatibility test vectors. Provide a password reset for accounts whose hashes require a separate transition. Require a fresh sign-in at cutover.
- Enforce permissions at the controller and query levels. Preserve faculty personal and school timetable access, student membership scoping, school staff permissions, and global admin controls. Check authorization again when serving printed timetables, exports, and historical runs.
- Preserve transactional imports, seed prefixes, roster memberships, and deletion rules. School deletion cascades its dependent records and directly scoped accounts, and detaches preserved rooms. Batch actions validate the entire selection before committing.

## 2. Move data and settings workflows into Symfony

- Port workbook templates, validation, exports, roster linking, and sample seeding to PHP. Use [the workbook spec](app/data_io/spec.py) and the [existing importer](timetable/django_workbook.py) to build parity fixtures. Preserve identifiers, reference validation, issue locations, account scope mappings, and all-or-nothing writes. Existing workbooks must round-trip, including unassigned rooms and student memberships.
- Use [the timetable configuration model](app/core/timetable_config.py) to generate the settings schema at build time. Store validated settings in Symfony and check cross-field rules against shared fixtures. Import the current `config/timetable.toml` at cutover. Reset uses the same shipped defaults, and each run gets its own immutable configuration snapshot.
- Port scoped timetable queries and download authorization from [the Django export code](timetable/exports.py). Build Excel, CSV, and PDF downloads from authorized rows in Symfony. Use the school and group metadata saved with each run to scope historical exports. Keep institution-wide diagnostics and solver snapshots restricted to global admins.

## 3. Add the one-shot solver command

Reuse the SQLAlchemy input and rendering adapters already exercised by [the Python CLI](app/run_timetable.py). The [current web worker](app/solver_worker.py) boots Django, and [its run implementation](app/django_worker.py) provides the progress, results, and error behavior to carry forward. Extract that behavior into a Python command independent of Django.

The proposed interfaces below are part of the implementation.

```text
Symfony Generate request
  -> create a run and save its config snapshot in private storage
  -> launch a detached Symfony console job for the run
  -> return the run ID so the browser can poll Symfony

Symfony console job
  -> start the Python solver with an argument array
  -> record solver progress and store the final result in PostgreSQL
  -> exit when the run finishes
```

Use a dedicated command such as `python -m app.solve_job --run-id <id> --config <snapshot> --output-dir <run-directory>`. The command reads scheduling inputs from a consistent PostgreSQL snapshot using SQLAlchemy and writes the solver input snapshot before solving. Emit machine-readable progress and a versioned result containing entries, calendar metadata, recorded school and group associations, validation, diagnostics, and the score report. Capture detailed logs separately from the user-facing status.

Start the job through the deployment's process manager so it survives the end of the HTTP request. Keep the database constraint that allows one active run, use the run ID to make retries safe, and recover jobs that fail to start or lose their heartbeat. Preserve cancel, timeout, failed-run diagnostics, and publication behavior. Register the Python cancellation handler before loading heavyweight solver dependencies. Store run files outside the public web directory and serve them through Symfony authorization.

Manual moves submit the draft for the same Python validator as a one-shot command. Symfony owns the resulting draft, parent-run linkage, and publication decision. Keep the original run available as a historical version.

## 4. Verify and cut over

- Compare Symfony and Django against the same isolated fixture for each role, including borrowed rooms, shared subjects, student batches, and historical run exports.
- Verify that login, records, accounts, constraints, imports, seeding, cleanup, and published views work with the Django HTTP service stopped. Check that ordinary requests start no Python process.
- Generate a run on demand, monitor it, cancel a second run, and verify that interrupted and failed runs recover correctly. Exercise a manual edit, validate the draft, and publish it. Run the Python worker in an environment without Django installed.
- Verify database migrations and scope rules, run Symfony tests and the Tailwind build, and keep the Python solver, validator, workbook compatibility, and sample-data tests in CI.
- Back up the existing database, settings, and run artifacts before switching traffic. Keep the Django API available for rollback until the Symfony cutover is accepted. Retire the Django web service and worker bootstrap after parity. Switch any retained API clients to Symfony before retiring the old endpoints.
