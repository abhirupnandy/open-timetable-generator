# Developer Guide

## Architecture

- Django owns the HTTP API in `django_project/`, `accounts/`, `records/`, and `timetable/`.
- Next.js serves the web UI on port 5090 and proxies `/api` to Django on port 8001 by default. The catch-all route in `frontend/app/` loads the React app in `frontend/src/`.
- `app/domain/` and `app/optimisation/` are framework-neutral solver code.
- PostgreSQL is the application database. Alembic and the SQLAlchemy models in `app/db/models/` own the schema. Django uses unmanaged mappings in `accounts/models.py`, `records/models.py` and `timetable/models.py`.
- Each timetable run launches `app.solver_worker` in an isolated process. The worker initializes Django, loads data through Django ORM adapters, runs CP-SAT, writes progress to `timetable_runs`, and generates exports.

The [Symfony portal](front/README.md) in `front/` uses EasyAdmin and Symfony voters. It calls the same Django API on behalf of the signed-in account.

See [MIGRATE.md](MIGRATE.md) for the planned transition to Symfony as the application and Python as an on-demand solver.

## Development startup

Install Python 3.14, uv, PostgreSQL, Node.js 22+ and npm. Create a PostgreSQL role and two databases. Run these commands as a PostgreSQL administrator.

```bash
createuser --pwprompt timetable
createdb --owner=timetable timetable
createdb --owner=timetable timetable_test
```

Copy `.env.example` to `.env` and fill in the PostgreSQL URLs for the `timetable` role.

```dotenv
DATABASE_URL=postgresql://timetable:replace-me@127.0.0.1:5432/timetable
TEST_DATABASE_URL=postgresql://timetable:replace-me@127.0.0.1:5432/timetable_test
```

Run the setup from the repository root.

```bash
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python manage.py verify_schema
```

Start Django in the first terminal.

```bash
uv run --locked --env-file .env python manage.py runserver 127.0.0.1:8001
```

Start Next.js in a second terminal.

```bash
cd frontend
npm ci
npm run dev
```

Open <http://localhost:5090/>. Set `BACKEND_URL` before running Next.js if Django uses a different address. To run the production build locally, run `npm run build` followed by `npm run preview`.

## Fresh database and accounts

Set `DATABASE_URL` to a new PostgreSQL database owned by your application role and apply the Alembic migrations.

```bash
uv run --locked alembic upgrade head
uv run --locked python manage.py verify_schema
uv run --locked python manage.py create_account
```

The command above creates a global administrator. After importing data or adding schools, use `create_account --school-id <id>` for a school administrator or add `--role COORDINATOR` for a school coordinator. School-scoped accounts are limited to their school. Global administrators manage schools, rooms, allocations and accounts.

For schema changes, add an Alembic migration and update the SQLAlchemy models and Django mappings together. Apply the migration with `uv run --locked alembic upgrade head`, then run `verify_schema` and `tests/db/test_migrations.py`.

## Data workflow

The workbook schema lives in `app/data_io/spec.py`. Keep the Django web importer and exporter in `timetable/django_workbook.py` aligned with the SQLAlchemy CLI in `app/data_io/`. Regenerate `samples/sample_data.xlsx` with `uv run --locked python scripts/generate_sample_data.py` after changing the workbook spec or styling. Update the expected counts in `tests/domain/test_db_input.py` when the sample data changes. Workbook import replaces scheduling data in one transaction while preserving login accounts. Account scopes follow the workbook school code, and replacement workbooks must include schools with login accounts.

The Symfony School Records cleanup uses `POST /api/v1/data/cleanup` to delete selected batches, schools, or all scheduling data. The database cascades school-owned records and scoped accounts, and retains rooms with a nullable school link. The legacy `/data/clear` route retains schools with scoped accounts.

## Checks

Set `TEST_DATABASE_URL` to a separate PostgreSQL database. Its role needs permission to create schemas. The tests apply Alembic migrations in isolated schemas and remove the schemas after use. CI uses PostgreSQL 18.

```bash
uv run --locked ruff check .
uv run --locked python manage.py check
uv run --locked pytest
```

The schema and seeded solver tests can also run on their own.

```bash
uv run --locked python manage.py verify_schema
uv run --locked pytest tests/db/test_migrations.py -q
uv run --locked pytest tests/integration/test_seeded_solver.py -q
```

Run the frontend checks from `frontend/`.

```bash
cd frontend
npm run typecheck
npm test -- --run
npm run build
```

## Room tenancy

Rooms belong to a school and may be shared. Global administrators manage room allocations. Both the solver and manual edits use the course school’s own, shared, or actively allocated rooms. Other schools can view shared/allocated room occupancy, but cannot edit another school’s room.

## Solver constraints and diagnostics

The database enforces one active run. The worker writes stage, log and heartbeat to the run record. Export files live in `output/runs/<id>/` by default. The run page displays loading, solving, validating and exporting stages, live elapsed time, CP-SAT statistics, penalties and export links. Infeasible runs include presolve diagnostics, enabled optional hard constraints, model statistics and native CP-SAT response diagnostics.

The [configuration model](app/core/timetable_config.py) defines supported settings. The model enforces session placement and faculty, student, and room overlaps. Candidate generation applies calendar availability, group blocks, room eligibility and capacity, delivery modes, and locks. See the [candidate builder](app/domain/scheduling_candidate_domains.py) and [model context](app/optimisation/model_context.py).

The [constraint builders](app/optimisation/constraints.py) apply configurable hard rules and objective terms. The [independent validator](app/domain/validator.py) checks placements, and [penalty calculators](app/optimisation/penalties.py) recompute objective values for the score report. Keep solver changes covered by `tests/optimisation/` and `tests/domain/`. Keep Django behavior covered by `tests/django/` and frontend behavior by `frontend/src/app.test.tsx`.
