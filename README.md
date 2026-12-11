# Open Timetable Generator

Institutional timetable-generation application: Django API and database integration, plus a CP-SAT timetable solver with configurable hard and soft constraints, an independent validator, a score report and CSV/Excel exports.

## Features

- Core domain entities: School, Course, Faculty, Room, Subject, AcademicGroup and TeachingAssignment, plus constraint inputs (unavailability, group blocked slots, session locks).
- Django compatibility APIs under `/api/v1`, Django ORM mappings, and Alembic migrations on PostgreSQL.
- CP-SAT solver (`app/optimisation`) built on per-slot occupancy, so model size grows linearly with the number of candidates.
- Every optional constraint is configured in `config/timetable.toml` (off / soft / hard, weights, parameters).
- Pre-solve diagnostics that explain infeasibility (empty domains, over-cap faculty, overloaded groups/room types, conflicting locks).
- Independent post-solve validator for every hard rule and independent calculators for every soft penalty, compared with the solver's own values in the score report.
- Exports: master CSV, master/day/faculty Excel workbooks (with a Summary sheet), printable days x periods grids per group/faculty/room, `score_report.json`.

## Technology stack

- Python 3.14
- uv
- Django
- SQLAlchemy 2.x
- Alembic
- PostgreSQL
- Pydantic v2
- pydantic-settings
- pytest
- pytest-asyncio
- httpx
- Ruff
- Node.js 20+ (frontend): Next.js, React 19, TypeScript, TanStack Query, Vitest

## Project structure

```text
open-timetable-generator/
├── app/
│   ├── django_worker.py   # isolated Django/CP-SAT worker
│   ├── core/              # settings, timetable_config.py (TOML config model)
│   ├── db/
│   │   └── models/
│   ├── domain/            # solver-independent scheduling model, diagnostics, validator
│   ├── export/            # CSV / Excel exporters
│   ├── optimisation/      # CP-SAT model, constraints, penalty calculators, score report
│   ├── schemas/
│   └── run_timetable.py   # command-line timetable generation
├── frontend/              # Next.js + React + TypeScript web UI
│   └── app/                # Next shell and catch-all route
├── config/
│   └── timetable.toml     # calendar, solver and constraint configuration
├── tests/
│   ├── api/
│   ├── core/
│   ├── db/
│   ├── domain/
│   ├── export/
│   ├── integration/
│   └── optimisation/
├── data/
│   ├── input/
│   └── output/
├── scripts/
├── docs/
├── migrations/
│   └── versions/
├── alembic.ini
├── pyproject.toml
├── uv.lock
├── .python-version
├── README.md
└── README_DEV.md
```

## Setup

From the project directory:

```bash
uv sync
```

The project pins Python 3.14 in `.python-version` and requires `>=3.14,<3.15`.

## Database

Create a PostgreSQL database owned by the application role. Copy `.env.example` to `.env` and set `DATABASE_URL` to the database connection URL. Django, SQLAlchemy, and Alembic all use this setting. An exported `DATABASE_URL` takes precedence over `.env`.

Create/update the schema with Alembic:

```bash
uv run alembic upgrade head
```

Rollback one migration:

```bash
uv run alembic downgrade -1
```

Restore it:

```bash
uv run alembic upgrade head
```

The application does not call `Base.metadata.create_all()`; schema creation is migration-controlled.

## Run the Django application

```bash
uv run --locked python manage.py runserver 127.0.0.1:8001
```

The API runs on `:8001`; the Next.js web application runs on `:5090`.

## Development setup on another machine

Requirements: Python 3.14, `uv`, PostgreSQL, Node.js 22+, and npm.

```bash
git clone <repository-url>
cd open-timetable-generator
cp .env.example .env
# Set DATABASE_URL to your PostgreSQL database.
uv sync --locked
uv run --locked alembic upgrade head
cd frontend && npm ci && cd ..
uv run --locked python manage.py verify_schema
```

Start Django and Next.js in separate terminals:

```bash
# Terminal 1
set -a; source .env; set +a
uv run --locked python manage.py runserver 127.0.0.1:8001
```

```bash
# Terminal 2
cd frontend
BACKEND_URL=http://127.0.0.1:8001 npm run dev -- --hostname 127.0.0.1
```

Open http://localhost:5090/. For a different backend port, change
`BACKEND_URL`; restart Next.js after changing it.

Create the first global administrator from the setup screen. Additional accounts can be created with `uv run --locked python manage.py create_account`; omit `--school-id` for a global admin or provide it for a school-scoped administrator. Import the sample or your institution's workbook, review constraints, and run a short test solve before using production data.

## Tests

```bash
uv run pytest
```

Set `TEST_DATABASE_URL` in `.env` or the process environment to a separate PostgreSQL database and give its test role permission to create schemas. Tests create and remove isolated schemas in that database. The seeded integration test imports `samples/sample_data.xlsx` and solves with a 20-second limit. Run frontend tests with `cd frontend && npm test`.

## Getting started (full workflow)

```bash
uv sync
uv run alembic upgrade head                        # create / update the database
cd frontend && npm install && npm run build && cd ..
uv run --locked python manage.py runserver 127.0.0.1:8001
```

Open http://localhost:5090/ and follow the checklist on the Overview page:

1. **Import data.** Download the blank Excel template (or the filled-in example), fill in one sheet per kind of record and upload it. The whole workbook is validated before anything is written. Every problem is listed with its sheet, row and column, and nothing changes until the file is clean. A successful import replaces all scheduling data. The global administrator manages workbook imports and exports. Imports preserve school-scoped accounts by school code and must retain the schools those accounts use.
2. **Review constraints.** The global administrator edits the calendar, solver limits and constraints on the Constraints page. Changes are saved to `config/timetable.toml` and validated (unknown keys, bad periods and negative weights are rejected with a message on the field).
3. **Generate.** The global administrator starts a run with a time limit, monitors it, and publishes the timetable when it is ready.
4. **View.** Browse the grids, print them, and download the CSV/Excel exports and the score report.

Every record can be edited afterwards on the Edit data pages. "Current data" on the Import page exports the database in the template format, so you can edit it in Excel and re-import it.

### Production server

Build Next.js, start Django/Gunicorn on `:8001`, and start Next.js on `:5090`:

```bash
git clone <repository-url>
cd open-timetable-generator
cp .env.example .env
# Set a unique DJANGO_SECRET_KEY and your allowed hosts in .env.
set -a; source .env; set +a
uv sync --locked
uv run --locked alembic upgrade head
cd frontend && npm ci && npm run build && npm run preview
# In a second terminal from the repository root:
./scripts/start_production.sh
```

Open `http://localhost:5090/`. Next.js proxies `/api` to Gunicorn at `http://127.0.0.1:8001`. If you change the backend address or port, set `BACKEND_URL` when building the frontend.

Set `DATABASE_URL` before running the script, for example
`postgresql://user:password@127.0.0.1:5432/timetable`. Keep the database and
`output/` directory backed up. Open the firewall only for the required port:

```bash
sudo ufw allow 5090/tcp
```

For a real public deployment, put Gunicorn behind Nginx or another TLS reverse
proxy, set `COOKIE_SECURE=true`, configure `CSRF_TRUSTED_ORIGINS` with the HTTPS
origin, and set a nonzero `SECURE_HSTS_SECONDS` only after HTTPS is confirmed.

### Data workbook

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

Sheets: Schools, Courses, Faculty, Rooms, Subjects, Groups, Assignments, plus optional StudentMemberships, Unavailability, GroupBlockedSlots, SessionLocks and RoomAllocations (rooms lent to another school). Subjects with a `school_code` belong to that school. A blank `school_code` makes a subject shared. Faculty `allowed_days` takes comma-separated days (`MONDAY, WEDNESDAY` or `MON, WED`). Records refer to each other by code (school code, course code, group code, faculty employee ID, room code), never by database ID. The Instructions sheet documents every column, and enum and boolean columns have dropdowns. `samples/sample_data.xlsx` is a complete multi-school example: SOAI, SCSET, SOL and SOM, with 50 faculty (30 in SCSET), 100 rooms, 100 subjects and 100 active assignments. After importing, create one global administrator and one school-scoped coordinator per school with `create_account`; school-scoped accounts are restricted to their school while the global administrator can manage all schools and shared-room allocations.

The same operations are available from the command line:

```bash
uv run python -m app.data_io template my_template.xlsx
uv run python -m app.data_io import filled_in.xlsx
uv run python -m app.data_io export current.xlsx
```

### Runs, failures and logs

Every run is stored in the `timetable_runs` table with its status, stage, progress log and results, so history survives restarts. A failed run records a short reason and the full detail. Examples:

- No data: "There are no active teaching assignments to schedule".
- Pre-solve problems: each problem is listed, such as faculty over their weekly cap, groups or room types over capacity, empty candidate domains, or conflicting locks.
- CP-SAT proved the problem infeasible: the enabled optional hard constraints are listed as candidates to relax.
- Time limit reached without a solution.
- Unexpected errors: the traceback is kept.

CSV and Excel downloads are built on request from the stored run result. School administrators and coordinators get sessions for the school recorded in the run, even if the course later moves to another school. Older entries use the recorded school name when a school code is unavailable. Entries without a recorded school are visible only to the global administrator. Faculty get their own sessions from the published timetable. The global administrator gets every school, with a School column to filter on. The score report and input snapshot are for global administrators only.

The Run history page lists all runs and can filter to failures. Runs interrupted by a server restart are marked failed. Server-side logs go to the console and `output/logs/app.log`.

## Web UI

The frontend is a Next.js + React + TypeScript app in `frontend/`. Next.js owns port 5090 and proxies API requests to Django on port 8001. Timetable runs start an isolated worker automatically; no separate solver process is needed.

```bash
cd frontend
npm install
npm run build          # creates the Next.js production bundle
cd ..                  # back to the repository root
uv run --locked python manage.py runserver
```

Start Django from the repository root. From `frontend/`, run the Next.js development server; Django owns the API.

For frontend development with hot reload, run Django on :8001 and the Next.js development server on :5090. Next.js proxies `/api` to Django:

```bash
cd frontend && npm run dev      # http://localhost:5090
```

Other scripts: `npm test` (Vitest + Testing Library) and `npm run typecheck`. Client-side routes such as `/timetable` are handled by the Next.js catch-all route.

Pages:

- **Overview**: setup checklist (import, constraints, generate, view), data counts and the latest run.
- **Import data**: template, example and current-data downloads, and upload with row-level validation errors.
- **Edit data**: list, filter, sort, add, edit and delete every resource, including unavailability, group blocked slots and session locks.
- **Generate**: start a solve with a time limit, watch its stages, then see the headline metrics, the score report (independent calculator vs solver) and download links for every export.
- **Run history**: every run with status and failure reason. Filter to failures, inspect the error details and log, or delete a run.
- **Timetable**: days x periods grid per group (including parent and batch sessions), faculty member or room, with lunch and blocked slots marked. The grid is print-friendly.
- **Constraints**: edit `config/timetable.toml` (calendar, solver, optional hard, flexible and soft constraints). The form is generated from the config's JSON schema, and you can save, discard or reset to defaults.

Solving runs in an isolated worker process through `POST /api/v1/timetable/runs`, and the UI polls `GET /api/v1/timetable/runs/{id}`. Live elapsed time is updated every second. Only one run can be active and one timetable can be published at a time. Runs are stored in the database, and their export files go to `output/runs/<id>/`.

If a page stays on "Loading" or shows "returned text/html instead of JSON" in dev mode, make sure Django is running on :8001 and restart `npm run dev`. `npm run build` only creates the bundle; use `npm run dev` for hot reload or `npm run preview` after a production build. Set `BACKEND_URL` if Django uses another port.

## Generate a timetable

```bash
uv run python -m app.run_timetable                      # uses config/timetable.toml
uv run python -m app.run_timetable --config my.toml --output-dir output
```

The run prints the configuration summary, solver status, objective, best bound, build/solve time and peak memory, validates the result against every hard rule, prints the score report and writes to `output/`:

- `timetable_master.csv`, `timetable_master.xlsx` (with a Summary sheet), `timetable_by_day.xlsx`, `timetable_by_faculty.xlsx`
- `grid_by_group.xlsx`, `grid_by_faculty.xlsx`, `grid_by_room.xlsx` (days x periods, printable)
- `score_report.json`

On the sample data the model has about 40k candidates and 58k variables, builds in under a second and peaks at about 2 GB RSS with 8 workers.

If the problem is infeasible, the run stops with the pre-solve diagnostics and the list of enabled optional hard constraints that could be relaxed.

## Constraint configuration

`config/timetable.toml` holds the calendar (days, period times, lunch position, global blocked slots such as Monday P6 TREP), solver settings and every optional constraint. Unknown keys are rejected.

- Always on (not configurable): each session placed exactly once; no faculty, student-population or room overlap; session fits in the day; room type, room capacity and online/in-person rules.
- Optional hard: `faculty_daily_span`, `faculty_weekly_cap`, `faculty_weekly_minimum`, `locked_sessions`, `group_blocked_slots`, `role_restrictions`.
- Flexible (`mode = "off" | "soft" | "hard"`): `no_session_across_lunch`, `faculty_max_consecutive`, `student_max_consecutive`.
- Soft (`enabled`, `weight`): `student_gaps` (S1), `student_min_free_periods` (S14), `subject_spreading` (S4), `faculty_workload_balance` (S2), `faculty_max_lectures_per_day` (S11), `faculty_time_preference` (S3), `avoid_periods`, `faculty_gaps`, `room_stability`, `subject_day_spacing`, `group_daily_load_balance`, `parallel_batch_labs`, `room_size_fit`, `faculty_compact_days`, `consistent_subject_time`, `faculty_daily_load`, `online_at_day_edges`, `faculty_preferred_day_off`, `stability_vs_previous`.

Web runs read the previous-timetable CSV from the configured output directory when `stability_vs_previous` is enabled.

Student populations follow the group hierarchy: a session for a group is attended by all of its leaf groups (batches). A parent group conflicts with its batches; sibling batches may run in parallel.

## API endpoints

Open [API docs](http://localhost:5090/api/docs) from the sidebar to browse the API and
try requests in Swagger UI. It uses your existing browser session, or you can sign
in with `POST /auth/login` in the docs. Download the [OpenAPI schema](http://localhost:5090/api/openapi.json)
for clients and other tooling.

All CRUD endpoints are under `/api/v1`:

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
- `/data/template`, `/data/sample`, `/data/export`, `/data/import` (raw .xlsx body), `/data/summary`, `/data/clear`
- `/timetable/config` (GET/PUT), `/timetable/config/schema`, `/timetable/config/reset`
- `/timetable/runs` (`?status_filter=failed`), `/timetable/runs/{id}` (GET/DELETE), `/timetable/runs/{id}/files/{name}`

Each CRUD resource provides GET list, POST create, GET by ID, PATCH by ID and DELETE by ID.

## Configuration

Environment variables supported by `pydantic-settings`:

```text
APP_NAME=Open Timetable Generator
APP_VERSION=0.1.0
DEBUG=true
DATABASE_URL=postgresql://timetable:your-password@127.0.0.1:5432/timetable
```

Use `.env` for local overrides. Environment files are ignored by Git.

## Scope boundary

Not implemented yet:

- combined classes / electives (one assignment, several groups), multiple faculty per session, open-elective blocks
- greedy warm start (a previous timetable can be used as a CP-SAT hint via `stability_vs_previous`)
- LNS and staged solving for large schools
- per-school caps on shared-room usage
- versioned timetable sessions
- LLM integration
- authentication/authorisation
- Redis/Celery/background jobs
- production deployment
