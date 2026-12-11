# Developer Guide

## Architecture

- Django owns the HTTP API in `django_project/`, `accounts/`, `records/`, and `timetable/`.
- Next.js owns the frontend in `frontend/app/` and proxies `/api` to Django.
- `app/domain/` and `app/optimisation/` are framework-neutral solver code.
- Alembic owns the existing database schema; Django models are unmanaged mappings.
- Each timetable run launches `app.solver_worker` in an isolated process. The worker initializes Django, loads data through Django ORM adapters, runs CP-SAT, writes progress to `timetable_runs`, and generates exports.

## Development startup

Create a PostgreSQL role and two databases. Run these commands as a PostgreSQL administrator.

```bash
createuser --pwprompt timetable
createdb --owner=timetable timetable
createdb --owner=timetable timetable_test
```

Copy `.env.example` to `.env`. Set `DATABASE_URL` and `TEST_DATABASE_URL` to the corresponding database URLs for the `timetable` role. The test suite uses isolated schemas in `timetable_test`.

```bash
uv sync --locked
uv run --locked alembic upgrade head
uv run --locked python manage.py verify_schema
```

Terminal 1 — Django API:

```bash
uv run --locked python manage.py runserver 127.0.0.1:8001
```

Terminal 2 — Next.js hot reload:

```bash
cd frontend
BACKEND_URL=http://127.0.0.1:8001 npm ci
npm run dev
```

Open `http://localhost:5090`. `npm run build` does not start a server. Use `npm run dev` for hot reload or `npm run preview` after a build.

## Fresh database and accounts

Set `DATABASE_URL` to a new, empty PostgreSQL database owned by your application role.

```bash
uv run --locked alembic upgrade head
uv run --locked python manage.py verify_schema
uv run --locked python manage.py create_account
uv run --locked python manage.py create_account --school-id 1
```

Omit `--school-id` for a global administrator. School-scoped administrators only see their school; global administrators manage schools, rooms, allocations, and accounts.

## Data workflow

The workbook schema is defined in `app/data_io/spec.py`. The template, sample workbook, export and importer must remain aligned. Workbook import replaces scheduling data in one transaction while preserving login accounts. Account scopes follow the workbook school code. Imports must include schools with login accounts, and clearing scheduling data retains those schools.

## Checks

```bash
uv run --locked python manage.py check
uv run --locked pytest
cd frontend
npm run typecheck
npm test -- --run
npm run build
```

## Room tenancy

Rooms belong to a school and may be shared. Global administrators manage room allocations. Both the solver and manual edits use the course school’s own, shared, or actively allocated rooms. Other schools can view shared/allocated room occupancy, but cannot edit another school’s room.

## Solver diagnostics

The database enforces one active run. The run page displays loading, solving, validating and exporting stages, live elapsed time, CP-SAT statistics, penalties and export links. Infeasible runs include presolve diagnostics, enabled optional hard constraints, model statistics and native CP-SAT response diagnostics.

Keep solver changes covered by `tests/optimisation/` and `tests/domain/`. Keep Django behavior covered by `tests/django/` and frontend behavior by `frontend/src/app.test.tsx`.
