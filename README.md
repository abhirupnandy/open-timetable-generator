# Open Timetable Generator

Open Timetable Generator schedules classes across multiple schools in an institution. It uses a Next.js web interface, a Django API, PostgreSQL and an OR-Tools CP-SAT solver.

## Features

- Core domain entities: School, Course, Faculty, Room, Subject, AcademicGroup and TeachingAssignment, plus constraint inputs (unavailability, group blocked slots, session locks).
- Django API under `/api/v1` with global administrator, school-scoped administrator and coordinator, and faculty access.
- Excel import for scheduling data and student rosters. The solver prevents clashes for shared students and supports joint classes for multiple groups in the same school.
- CP-SAT solver with configurable hard constraints and weighted preferences.
- Every optional constraint is configured in `config/timetable.toml` (off / soft / hard, weights, parameters).
- Pre-solve diagnostics that explain infeasibility (empty domains, over-cap faculty, overloaded groups/room types, conflicting locks).
- Independent post-solve validator for every hard rule and independent calculators for every soft penalty, compared with the solver's own values in the score report.
- Export CSV and Excel timetables, open printable PDF grids by group, faculty or room, and download the solver score report.

## Symfony and EasyAdmin portal

The separate Symfony frontend in `front/` shares the Django API and accounts. It supports administrators, coordinators, faculty and students. [Set up the Symfony portal](front/README.md).

In the Symfony portal, global administrators can use **Imports** to upload and export workbooks or add a configurable fictional dataset. [Imports workspace](front/README.md#imports).

The plan for running Symfony as the application with an on-demand Python solver is in [MIGRATE.md](MIGRATE.md).

## Setup

You need Python 3.14, uv, PostgreSQL, Node.js 22+ and npm.

Create a PostgreSQL database owned by your application role. See the [developer setup](README_DEV.md#development-startup) for example commands. From the repository root, copy the environment template:

```bash
cp .env.example .env
```

Set `DATABASE_URL` in `.env` to your PostgreSQL connection URL. Django, SQLAlchemy and Alembic use this setting. A process environment value takes precedence over the file.

```bash
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python manage.py verify_schema
```

Start Django from the repository root:

```bash
uv run --locked --env-file .env python manage.py runserver 127.0.0.1:8001
```

In a second terminal, start Next.js:

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5090/>. Next.js proxies API requests to `http://127.0.0.1:8001` by default. Set `BACKEND_URL` before starting Next.js if Django uses a different address.

Create the first global administrator from the setup screen. To create additional accounts from the command line, see [fresh database and accounts](README_DEV.md#fresh-database-and-accounts).

## Getting started

Follow the checklist on the Overview page.

1. **Import data.** Download the blank Excel template (or the filled-in example), fill in one sheet per kind of record and upload it. The whole workbook is validated before anything is written. Every problem is listed with its sheet, row and column, and nothing changes until the file is clean. A successful import replaces all scheduling data. The global administrator manages workbook imports and exports. Imports preserve school-scoped accounts by school code and must retain the schools those accounts use.
2. **Review constraints.** The global administrator edits the calendar, solver limits and constraints on the Constraints page. Changes are saved to `config/timetable.toml` and validated (unknown keys, bad periods and negative weights are rejected with a message on the field).
3. **Generate.** The global administrator starts a run with a time limit, monitors it, and publishes the timetable when it is ready.
4. **View.** Browse the grids, open printable PDFs, and download the CSV/Excel exports and the score report available to your role.

Every record can be edited afterwards on the Edit data pages. "Current data" on the Import page exports the database in the template format, so you can edit it in Excel and re-import it.

## Data workbook

In **Import data → Student rosters**, download the roster template. Fill in
`enrollment_number` and `name` on the `Students` sheet. Use Excel text cells for
enrollment numbers with leading zeros. Select an existing group or batch, or enter the
details for a new one. Enter the institutional email domain to generate addresses in the
form `enrollment_number@domain`. Imports match an existing student by enrollment
number, and add memberships to the selected group. Select **Replace this group's direct
roster** to remove old memberships from that group when importing a complete roster.

The full scheduling workbook can carry roster data on its optional `StudentMemberships`
sheet. Use one row per `enrollment_number` and `group_code` pair with the student's
`name` and `email`. All groups that share a student use the same enrollment number.
Membership assigned to a batch also counts for its parent group. New runs keep sessions
with shared students in separate slots.

The sample workbook includes 505 fictional students across BTech CSE years 1–3 and
first-year BCA Software Engineering, BSc Data Science, MCA and MTech.

The required sheets are Schools, Courses, Faculty, Rooms, Subjects, Groups and Assignments. Optional sheets include StudentMemberships, Unavailability, GroupBlockedSlots, SessionLocks and RoomAllocations. Subjects with a `school_code` belong to that school. A blank `school_code` makes a subject shared. Faculty `allowed_days` takes comma-separated days (`MONDAY, WEDNESDAY` or `MON, WED`). Records refer to each other by code, such as school code, course code, group code, faculty employee ID or room code. The Instructions sheet documents every column, and enum and boolean columns have dropdowns. The [sample workbook](samples/sample_data.xlsx) includes four schools, 50 faculty, 100 rooms, 100 subjects and 100 active assignments.

The same operations are available from the command line:

```bash
uv run python -m app.data_io template my_template.xlsx
uv run python -m app.data_io import filled_in.xlsx
uv run python -m app.data_io export current.xlsx
```

## Runs, failures and logs

Every run is stored in the `timetable_runs` table with its status, stage, progress log and results, so history survives restarts. A failed run records a short reason and the full detail. Examples:

- No data: "There are no active teaching assignments to schedule".
- Pre-solve problems: each problem is listed, such as faculty over their weekly cap, groups or room types over capacity, empty candidate domains, or conflicting locks.
- CP-SAT proved the problem infeasible: the enabled optional hard constraints are listed as candidates to relax.
- Time limit reached without a solution.
- Unexpected errors: the traceback is kept.

CSV and Excel downloads are built on request from the stored run result. School administrators and coordinators get sessions for the school recorded in the run, even if the course later moves to another school. Older entries use the recorded school name when a school code is unavailable. Entries without a recorded school are visible only to the global administrator. Faculty get their own sessions from the published timetable. The Symfony portal also lets faculty browse and print published faculty schedules for their own school. The global administrator gets every school, with a School column to filter on. The score report and input snapshot are for global administrators only.

The Run history page lists all runs and can filter to failures. Runs interrupted by a server restart are marked failed. Server-side logs go to the console and `output/logs/app.log`.

## Web UI

- **Overview**: setup checklist (import, constraints, generate, view), data counts and the latest run.
- **Import data**: template, example and current-data downloads, and upload with row-level validation errors.
- **Edit data**: list, filter, sort, add, edit and delete every resource, including unavailability, group blocked slots and session locks.
- **Generate**: start a solve with a time limit, watch its stages, then see the headline metrics, the score report (independent calculator vs solver) and download links for every export.
- **Run history**: every run with status and failure reason. Filter to failures, inspect the error details and log, or delete a run.
- **Timetable**: days × periods grid by group, faculty member or room, with lunch and blocked slots marked. Group grids include relevant parent, batch and joint sessions. Use **Print / PDF** to open a printable copy.
- **Constraints**: edit `config/timetable.toml` (calendar, solver, optional hard, flexible and soft constraints). The form is generated from the config's JSON schema, and you can save, discard or reset to defaults.

Solving runs in an isolated worker process through `POST /api/v1/timetable/runs`, and the UI polls `GET /api/v1/timetable/runs/{id}`. Live elapsed time is updated every second. Only one run can be active and one timetable can be published at a time. Runs are stored in the database, and their export files go to `output/runs/<id>/`.

If an API request returns HTML instead of JSON during development, check that Django is running at the address configured in Next.js. Restart the frontend after changing `BACKEND_URL`.

## Generate a timetable

```bash
uv run python -m app.run_timetable                      # uses config/timetable.toml
uv run python -m app.run_timetable --config my.toml --output-dir output
```

The run prints the configuration summary, solver status, objective, best bound, build/solve time and peak memory, validates the result against every hard rule, prints the score report and writes to `output/`:

- `timetable_master.csv`, `timetable_master.xlsx` (with a Summary sheet), `timetable_by_day.xlsx`, `timetable_by_faculty.xlsx`
- `grid_by_group.xlsx`, `grid_by_faculty.xlsx`, `grid_by_room.xlsx` (days x periods, printable)
- `score_report.json`

If the problem is infeasible, the run stops with the pre-solve diagnostics and the list of enabled optional hard constraints that could be relaxed.

## Constraint configuration

`config/timetable.toml` holds the calendar (days, period times, lunch position, global blocked slots such as Monday P6 TREP), solver settings and every optional constraint. Unknown keys are rejected.

The solver places each session once and checks faculty, student and room conflicts. Student conflicts include the group hierarchy and explicit roster memberships. Sibling batches can run in parallel when they have no students in common.

For a class delivered once to several groups in the same school, create a standalone academic group, assign the class to it, and list the participating group codes in `config/timetable.toml`.

```toml
[[joint_groups]]
group = "ENV-BTECH-BSC"
members = ["BTECH-G2", "BSC-Y1"]
```

The joint class uses one faculty member and a room large enough for the combined attendance. The solver blocks time for every participating group, and the class appears on each group's timetable. Use session locks to keep selected sessions at a fixed day and period, with an optional room.

The [developer guide](README_DEV.md#solver-constraints-and-diagnostics) links to the supported constraint settings and their implementation. When `stability_vs_previous` is enabled, web runs read the previous-timetable CSV from the configured output directory.

## API endpoints

Open [API docs](http://localhost:5090/api/docs) from the sidebar to browse the API and
try requests in Swagger UI. It uses your existing browser session, or you can sign
in with `POST /auth/login` in the docs. Download the [OpenAPI schema](http://localhost:5090/api/openapi.json)
for clients and other tooling.

The API uses the `/api/v1` prefix. Common routes include:

- `/schools`
- `/courses`
- `/faculty`
- `/rooms`
- `/subjects`
- `/groups`
- `/assignments`
- `/unavailability` (faculty/room unavailable period ranges; shared rooms record external bookings here)
- `/group-blocked-slots` (e.g. Year 1 sports, applies to the group and its batches)
- `/session-locks` (pin a session to a day/start period and optionally a room)
- `/data/template`, `/data/sample`, `/data/export`, `/data/import` (raw .xlsx body), `/data/student-roster`, `/data/summary`, `/data/clear`
- `/timetable/config` (GET/PUT), `/timetable/config/schema`, `/timetable/config/reset`
- `/timetable/runs` (`?status_filter=failed`), `/timetable/runs/{id}` (GET/DELETE), `/timetable/runs/{id}/pdf`, `/timetable/runs/{id}/files/{name}`

Each CRUD resource provides GET list, POST create, GET by ID, PATCH by ID and DELETE by ID.

## Production server

Set `DATABASE_URL`, a unique `DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS` and `DEBUG=false` in `.env`. Install the locked dependencies and apply migrations from the repository root.

```bash
uv sync --locked
uv run --locked alembic upgrade head
BIND_ADDRESS=127.0.0.1 ./scripts/start_production.sh
```

In a second terminal, build and start Next.js.

```bash
cd frontend
npm ci
npm run build
npm run preview
```

Next.js serves port 5090 and proxies API requests to Gunicorn on port 8001. If you use a different backend address, set `BACKEND_URL` when building Next.js. For public deployment, use a TLS reverse proxy and set `COOKIE_SECURE=true`. Back up the PostgreSQL database and the run exports in `output/`.

## Development and tests

See the [developer guide](README_DEV.md) for the project architecture, PostgreSQL test database setup and checks.
